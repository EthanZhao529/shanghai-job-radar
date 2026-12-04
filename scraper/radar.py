# -*- coding: utf-8 -*-
"""上海岗位雷达 —— 抓取 + 打分 + 合并。

数据源（都是公开页面，不登录、不绕验证）：
  1. 应届生求职网：各专业分类「上海」页第 1 页（列表页公开，翻页有验证就不翻，靠每天多次抓第 1 页累积）
  2. 外企官方招聘系统 Workday：公司官网招聘页本身调用的公开搜索接口，搜 Shanghai

输出：data/jobs.json、data/status.json
运行：python scraper/radar.py
"""
import json, re, time, os, sys, datetime as dt
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, 'data')
UA = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
                     '(KHTML, like Gecko) Chrome/131.0 Safari/537.36',
      'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8'}
BJ = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime.now(BJ)
TODAY = NOW.date()
KEEP_DAYS = 45          # 发布超过 45 天的岗位不再展示
MIN_SCORE = 25          # 低于这个分数的不收录

# ---------------------------------------------------------------- 打分规则
MARKET_CORE = ['市场', '营销', '品牌', '推广', '公关', '新媒体', '传播', 'marketing', 'brand', 'market ',
               'market-', 'communication', 'pr specialist']
MARKET_MT = ['管培', '管理培训生', 'management trainee', ' mt ', 'ldp', '营销培训生', '销售培训生', '市场培训生']
MT_NOT_MKT = ['供应链', '生产', '工艺', '研发', '财务', 'hr', '人力', '采购', '物流', '质量', '技术', '检测', '营运']
MARKET_OPS = ['运营', '内容', '用户增长', 'campaign', 'content', 'e-commerce', '电商']
MARKET_BIZ = ['商务', ' bd', 'business development', '产品专员', 'product specialist', '产品经理助理',
              'market specialist', 'market development']
MARKET_SALES = ['销售', 'sales', '客户', 'account', '渠道']

ENV_CORE = ['环境', '环保', '水务', '水处理', '污水', '废水', '给排水', '水资源', '水文', '水利', '地下水',
            '土壤', '修复', '生态', 'ehs', 'hse', '安全环保', '碳', 'esg', '可持续', 'sustainab',
            'environment', 'water', 'lca', '环评', '固废', '减排', 'climate', '气候', '绿色', 'carbon', 'ecology']
ENV_LAB = ['检测', '监测', '化验', '分析员', '分析检测', '实验室', ' lab', 'application', '应用工程师', '应用专员',
           '技术支持', 'technical solution', 'chromatograph', '色谱', '光谱', '采样']
ENV_COMPANY = ['环境', '环保', '水务', '水利', '检测', '生态', '环科', '环能', '水环境', '节能', '碳', '监测']
ENV_ADJ = ['新能源', '光伏', '储能', '节能', '能效', '氢能', '风电', '低碳']           # 相近行业：新能源/节能
ENV_INDUSTRY = ['分析仪器', '水处理', '环境/ESG咨询', '水工业']                         # 外企行业标签视同环保相关

CAMPUS = ['校招', '校园', '应届', '2027', '27届', '管培', '培训生', 'graduate', 'trainee', 'campus',
          '储备', 'ldp', 'evergreen']
INTERN = ['实习', 'intern']
SENIOR = ['senior', 'sr.', 'sr ', 'manager', 'director', 'head', 'lead', 'principal', 'vp', 'expert',
          '经理', '总监', '主管', '高级', '资深', '负责人', '专家', 'chief', 'leader']
SENIOR_OK = ['管培', '储备', '培训生', 'trainee', 'assistant manager']   # 带这些词的“经理”不算资深
DROP = ['博士后', '博士', '教师', '教职', '讲师', '辅导员', '司机', '保洁', '普工', '操作工', '电销', '房产',
        '置业', '保险', '贷款', '医生', '护士', '药师', '厨师', '会计', '出纳', '律师', '法务', '审计',
        '软件开发', '开发工程师', 'java', '前端', '后端', '算法', '测试工程师', '嵌入式', '韩语', '日语',
        '德语', '法语', '西班牙语', '俄语', '小语种', 'clinical', ' cra ', '临床', '医学', 'credit', 'finance', 'audit',
        'procurement', 'buyer', 'sourcing', ' it ', ' sap ', 'accountant', 'payroll', '税务', '门店', '店长', '导购',
        '主播', '机修', '电工', '焊工', '保安', '县镇', 'regulatory', 'hr', '人力', '招聘', '声学', '编辑']
COMPANY_DROP = ['证券', '保险', '学校', '教育', '学院', '房屋', '地产', '置业', '银行', '学会', '幼儿园']


def has(text, words):
    t = ' ' + text.lower() + ' '
    return [w for w in words if w in t]


def score_job(title, company='', desc='', cat_hint='', industry=''):
    """返回 (score, track, kind, reasons)；score<0 表示直接丢弃。"""
    t = title.lower()
    full = f'{title} {company}'.lower()
    reasons = []
    if has(t, DROP) or ('研究员' in t and '助理' not in t) or has(company, COMPANY_DROP):
        return -1, '', '', []
    m = 0
    if has(t, MARKET_CORE): m += 30; reasons.append('市场/品牌')
    if has(t, MARKET_BIZ): m += 18; reasons.append('商务/产品')
    if has(t, MARKET_OPS): m += 15; reasons.append('运营/内容')
    if has(t, MARKET_SALES): m += 10; reasons.append('销售/客户')
    if has(t, MARKET_MT) and not has(t, MT_NOT_MKT): m += 15; reasons.append('管培生')
    e = 0
    if has(t, ENV_CORE): e += 30; reasons.append('环境/水/碳')
    if has(t, ENV_LAB): e += 15; reasons.append('检测/应用')
    if has(t, ENV_ADJ): e += 15; reasons.append('新能源/节能')
    if 'application' in t and industry == '分析仪器': e += 10
    env_co = bool(has(company, ENV_COMPANY) or industry in ENV_INDUSTRY or has(company, ENV_ADJ))
    if env_co: e += 15; reasons.append('环保类公司')
    if m == 0 and e == 0:
        return -1, '', '', []
    # 来源分类只加分，不单独决定方向
    if cat_hint == 'market' and m: m += 8
    if cat_hint == 'env' and e: e += 8
    title_env = bool(has(t, ENV_CORE) or has(t, ENV_LAB) or has(t, ENV_ADJ))
    if m > 0 and (title_env or env_co):
        track = 'cross'; s = max(m, e) + 20; reasons.insert(0, '专业×市场交叉')
    elif m > 0:
        track = 'market'; s = m + 10        # 市场方向整体加权（用户定的优先级）
    else:
        track = 'env'; s = e + (10 if title_env else 0)
    kind = '社招'
    if has(t, INTERN):
        kind = '实习'; s -= 12
    elif has(full, CAMPUS):
        kind = '校招'; s += 15
    if has(t, SENIOR) and not has(t, SENIOR_OK):
        s -= 40; reasons.append('偏资深')
    if '硕士' in desc or 'master' in desc.lower():
        s += 4
    return min(s, 100), track, kind, reasons


def exp_years(desc):
    """从岗位描述里找经验年限要求（取最小的合理数字）。"""
    if not desc:
        return None
    d = re.sub(r'<[^>]+>', ' ', desc)
    nums = []
    for pat in [r'(\d{1,2})\s*年(?:及)?以上', r'至少\s*(\d{1,2})\s*年', r'(\d{1,2})\s*[-~至到]\s*\d{1,2}\s*年',
                r'(\d{1,2})\+?\s*years?', r'minimum\s+(?:of\s+)?(\d{1,2})', r'at least\s+(\d{1,2})']:
        for x in re.findall(pat, d, flags=re.I):
            try:
                n = int(x)
                if 1 <= n <= 15:
                    nums.append(n)
            except ValueError:
                pass
    return min(nums) if nums else None


# ---------------------------------------------------------------- 来源 1：应届生求职网
YJS_CATS = [('huanjing', 'env', '环境'), ('dili', 'env', '天文地理'), ('huaxue', 'env', '化学化工'),
            ('yingxiao', 'market', '市场营销'), ('meiti', 'market', '媒体广告'), ('guanli', '', '管理'),
            ('buxian', '', '专业不限')]
YJS_ROW = re.compile(r'<tr class="jobli">.*?href="([^"]+)"[^>]*>([^<]+)</a>.*?<span>([^<]*)</span>.*?'
                     r'<span class="sub">([^<]*)</span>.*?<span class="sub">(\d{4}-\d{2}-\d{2})</span>', re.S)


def fetch_yjs():
    out, errs = [], []
    s = requests.Session()
    for slug, hint, label in YJS_CATS:
        url = f'https://www.yingjiesheng.com/major/{slug}/shanghai/'
        try:
            r = s.get(url, headers=UA, timeout=25)
            r.encoding = 'gbk'
            rows = YJS_ROW.findall(r.text)
            if not rows:
                errs.append(f'{label}:0条(可能被验证拦截)')
            for href, raw, loc, src, date in rows:
                raw = raw.strip()
                m = re.match(r'\[([^\]]*)\]\s*(.*)', raw)
                cities, rest = (m.group(1), m.group(2)) if m else ('', raw)
                parts = rest.split(' ', 1)
                company, role = (parts[0], parts[1]) if len(parts) == 2 else (rest, rest)
                jid = 'yjs:' + re.sub(r'\D', '', href.split('/')[-1])
                out.append(dict(id=jid, title=role.strip(), company=company.strip(), city=cities or loc,
                                url=href.replace('http://', 'https://'), posted=date, source='应届生求职网',
                                origin=src.strip(), cat=label, hint=hint))
        except Exception as e:
            errs.append(f'{label}:{type(e).__name__}')
        time.sleep(1.5)
    return out, errs


# ---------------------------------------------------------------- 来源 2：外企官网（Workday）
WORKDAY = [
    # tenant, wd, site, 中文名, 行业标签
    ('thermofisher', 'wd5', 'ThermoFisherCareers', '赛默飞 Thermo Fisher', '分析仪器'),
    ('agilent', 'wd5', 'Agilent_Careers', '安捷伦 Agilent', '分析仪器'),
    ('agilent', 'wd5', 'Agilent_Student_Careers', '安捷伦 Agilent', '分析仪器'),
    ('ecolab', 'wd1', 'Ecolab_External', '艺康 Ecolab（纳尔科水处理）', '水处理'),
    ('erm', 'wd3', 'ERM_Careers', '环境资源管理 ERM', '环境/ESG咨询'),
    ('erm', 'wd3', 'ERM_EarlyCareers', '环境资源管理 ERM', '环境/ESG咨询'),
    ('wattswater', 'wd5', 'External', '沃茨水工业 Watts', '水工业'),
    ('dupont', 'wd5', 'Jobs', '杜邦 DuPont', '材料'),
    ('3m', 'wd1', 'Search', '3M 中国', '多元化工'),
    ('dow', 'wd1', 'ExternalCareers', '陶氏 Dow', '化工'),
    ('evonik', 'wd3', 'External_Careers', '赢创 Evonik', '特种化工'),
    ('covestro', 'wd3', 'cov_external', '科思创 Covestro', '材料/可持续'),
    ('shell', 'wd3', 'ShellCareers', '壳牌 Shell', '能源'),
    ('jci', 'wd5', 'JCI', '江森自控 Johnson Controls', '楼宇节能'),
    ('carrier', 'wd5', 'jobs', '开利 Carrier', '暖通节能'),
    ('mdlz', 'wd3', 'External', '亿滋 Mondelēz', '快消'),
    ('mars', 'wd3', 'External', '玛氏 Mars', '快消'),
    ('coke', 'wd1', 'coca-cola-careers', '可口可乐 Coca-Cola', '快消'),
    ('kimberlyclark', 'wd1', 'GLOBAL', '金佰利 Kimberly-Clark', '快消'),
    ('jj', 'wd5', 'JJ', '强生 J&J', '医疗健康'),
]
WD_MAX_PAGES = 6
WD_MAX_DETAIL = 90


def posted_from_text(s):
    s = (s or '').lower()
    if 'today' in s: return TODAY
    if 'yesterday' in s: return TODAY - dt.timedelta(days=1)
    m = re.search(r'(\d+)\+?\s*days', s)
    if m: return TODAY - dt.timedelta(days=int(m.group(1)))
    return None


def fetch_workday(old):
    out, errs, detail_budget, ok_tenants = [], [], WD_MAX_DETAIL, set()
    s = requests.Session()
    s.headers.update({**UA, 'Accept': 'application/json', 'Content-Type': 'application/json'})
    for ten, wd, site, cname, ind in WORKDAY:
        s.headers['Referer'] = f'https://{ten}.{wd}.myworkdayjobs.com/{site}'
        base = f'https://{ten}.{wd}.myworkdayjobs.com/wday/cxs/{ten}/{site}'
        got = 0
        try:
            for page in range(WD_MAX_PAGES):
                r = s.post(base + '/jobs', json={'appliedFacets': {}, 'limit': 20, 'offset': page * 20,
                                                  'searchText': 'Shanghai'}, timeout=30)
                r.raise_for_status()
                d = r.json()
                posts = d.get('jobPostings', [])
                for j in posts:
                    loc = j.get('locationsText', '') or ''
                    path = j.get('externalPath', '') or ''
                    if 'shanghai' not in (loc + path).lower():
                        continue
                    title = (j.get('title') or '').strip()
                    sc, track, kind, why = score_job(title, cname, '', '', ind)
                    if sc < MIN_SCORE:
                        continue
                    req = (j.get('bulletFields') or [''])[0]
                    jid = f'wd:{ten}:{req or path}'
                    item = dict(id=jid, title=title, company=cname, city='上海', industry=ind,
                                url=f'https://{ten}.{wd}.myworkdayjobs.com/{site}{path}',
                                source='外企官网', origin='Workday 官方招聘页',
                                posted=str(posted_from_text(j.get('postedOn')) or ''), hint='')
                    prev = old.get(jid)
                    if prev and prev.get('detail'):
                        for k in ('posted', 'deadline', 'exp_years', 'detail', 'desc_hint'):
                            if prev.get(k) is not None:
                                item[k] = prev[k]
                    elif detail_budget > 0:
                        detail_budget -= 1
                        try:
                            dr = s.get(base + path, timeout=30).json().get('jobPostingInfo', {})
                            desc = dr.get('jobDescription', '') or ''
                            item['posted'] = dr.get('startDate') or item['posted']
                            if dr.get('endDate'):
                                item['deadline'] = dr['endDate']
                            item['exp_years'] = exp_years(desc)
                            item['desc_hint'] = 'master' if ('硕士' in desc or 'master' in desc.lower()) else ''
                            item['detail'] = True
                            time.sleep(0.4)
                        except Exception:
                            pass
                    out.append(item)
                    got += 1
                if (page + 1) * 20 >= d.get('total', 0) or not posts:
                    break
                time.sleep(0.5)
            ok_tenants.add(ten)
        except requests.HTTPError as e:
            errs.append(f'{cname}:HTTP {e.response.status_code if e.response is not None else ""}')
        except Exception as e:
            errs.append(f'{cname}:{type(e).__name__}')
        time.sleep(0.8)
    return out, errs, ok_tenants


# ---------------------------------------------------------------- 合并
def load(name, default):
    p = os.path.join(DATA, name)
    if os.path.exists(p):
        with open(p, encoding='utf-8') as f:
            return json.load(f)
    return default


def save(name, obj):
    with open(os.path.join(DATA, name), 'w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)


def main():
    # --only yjs：只抓应届生（云端用，外企官网对云服务器限流）；--only wd：只抓外企官网（本机定时任务用）
    only = sys.argv[sys.argv.index('--only') + 1] if '--only' in sys.argv else 'all'
    old_list = load('jobs.json', {'jobs': []}).get('jobs', [])
    old = {j['id']: j for j in old_list}
    prev_status = load('status.json', {}) or {}
    stamp = NOW.strftime('%Y-%m-%d %H:%M')
    status = {'checked_at': stamp, 'sources': dict(prev_status.get('sources', {}))}

    def put(name, ok, **kw):
        last_ok = stamp if ok else status['sources'].get(name, {}).get('last_ok')
        status['sources'][name] = {'ok': ok, 'checked_at': stamp, 'last_ok': last_ok, **kw}

    yjs, wd, ok_tenants = [], [], set()
    if only in ('all', 'yjs'):
        yjs, yerr = fetch_yjs()
        put('应届生求职网', len(yjs) > 0, raw=len(yjs), errors=yerr)
    if only in ('all', 'wd'):
        wd, werr, ok_tenants = fetch_workday(old)
        put('外企官网', len(ok_tenants) >= len({w[0] for w in WORKDAY}) // 2,
            kept=len(wd), companies_ok=len(ok_tenants), errors=werr)

    seen_now = {}
    for it in yjs:
        sc, track, kind, why = score_job(it['title'], it['company'], '', it['hint'])
        if sc < MIN_SCORE:
            continue
        it.update(score=sc, track=track, kind=kind, reasons=why)
        seen_now[it['id']] = it
    for it in wd:
        sc, track, kind, why = score_job(it['title'], it['company'], it.get('desc_hint', ''), '', it.get('industry', ''))
        ey = it.get('exp_years')
        if ey and ey >= 3:
            sc -= 25; why = why + [f'要求{ey}年+经验']
        elif ey and ey <= 2:
            why = why + [f'{ey}年经验即可']
        it.update(score=sc, track=track, kind=kind, reasons=why)
        seen_now[it['id']] = it

    merged = {}
    today = str(TODAY)
    for jid, it in seen_now.items():
        prev = old.get(jid, {})
        it['first_seen'] = prev.get('first_seen', today)
        it['last_seen'] = today
        it['active'] = True
        merged[jid] = it
    # 本次没抓到的旧岗位：外企官网=已下线；应届生=只抓第1页，没出现不代表下线，按发布时间保留
    for jid, it in old.items():
        if jid in merged:
            continue
        if jid.startswith('wd:') and jid.split(':')[1] in ok_tenants:
            it['active'] = False
        merged[jid] = it
    cutoff = TODAY - dt.timedelta(days=KEEP_DAYS)
    jobs = []
    for it in merged.values():
        ref = it.get('posted') or it.get('first_seen')
        try:
            if dt.date.fromisoformat(ref) < cutoff:
                continue
        except Exception:
            pass
        if it.get('score', 0) < 12:
            continue
        if it['id'].startswith('wd:') and not it.get('active', True):
            # 外企下线超过 7 天就不再展示
            try:
                if dt.date.fromisoformat(it.get('last_seen', today)) < TODAY - dt.timedelta(days=7):
                    continue
            except Exception:
                pass
        it.pop('hint', None)
        jobs.append(it)
    best = {}
    for it in jobs:
        k = (it['company'], it['title'])
        if k not in best or (it.get('posted') or '') > (best[k].get('posted') or ''):
            best[k] = it
    jobs = list(best.values())
    jobs.sort(key=lambda j: (j.get('score', 0), j.get('posted', '')), reverse=True)
    save('jobs.json', {'updated_at': NOW.strftime('%Y-%m-%d %H:%M'), 'count': len(jobs), 'jobs': jobs})
    status['total'] = len(jobs)
    save('status.json', status)
    print(json.dumps(status, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()

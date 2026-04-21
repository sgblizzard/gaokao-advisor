#!/usr/bin/env python3
"""
advisor_scenarios.py — 家庭背景顾问场景测试

设计10个典型学生画像，输出顾问建议，人工验证逻辑是否符合现实。
运行方式: python3 advisor_scenarios.py
"""

import sys
sys.path.insert(0, '.')

from engine.advisor import FamilyProfile, MajorAdvisor

advisor = MajorAdvisor()

# ── 场景定义 ──────────────────────────────────────────────────────────────────

SCENARIOS = [
    {
        'id': 'S1',
        'label': '农村寒门·第一代·方向未定',
        'desc':  '贵州农村，父母务农，家里第一个考大学，不知道选什么专业',
        'profile': FamilyProfile(
            economic_tier='贫困',
            parental_background=[],
            career_priority='未确定',
            risk_tolerance='稳健',
            family_support_years=5,
            first_gen_college=True,
            postgrad_willing='否',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S2',
        'label': '工薪·收入最大化·理工倾向',
        'desc':  '湖南普通工薪家庭，父亲工厂工程师，目标毕业赚大钱',
        'profile': FamilyProfile(
            economic_tier='工薪',
            parental_background=['technical'],
            career_priority='收入最大化',
            risk_tolerance='稳健',
            family_support_years=6,
            first_gen_college=False,
            postgrad_willing='视情况',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S3',
        'label': '中产·政府背景·就业稳定',
        'desc':  '广东中产，父母均为公务员，希望毕业进体制内',
        'profile': FamilyProfile(
            economic_tier='中产',
            parental_background=['government'],
            career_priority='就业稳定',
            risk_tolerance='保守',
            family_support_years=8,
            first_gen_college=False,
            postgrad_willing='考研',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S4',
        'label': '工薪·医疗背景·想学医',
        'desc':  '四川工薪家庭，母亲是护士，自己也想学临床医学',
        'profile': FamilyProfile(
            economic_tier='工薪',
            parental_background=['medical'],
            career_priority='社会地位',
            risk_tolerance='稳健',
            family_support_years=6,
            first_gen_college=False,
            postgrad_willing='考研',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S5',
        'label': '中产·兴趣优先·想学文史',
        'desc':  '北京中产，父母支持孩子兴趣，学生喜欢历史和文学',
        'profile': FamilyProfile(
            economic_tier='中产',
            parental_background=['education'],
            career_priority='个人兴趣',
            risk_tolerance='稳健',
            family_support_years=10,
            first_gen_college=False,
            postgrad_willing='考研',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S6',
        'label': '富裕·法律背景·地位导向',
        'desc':  '上海富裕家庭，父亲律师，希望孩子也走法学路线提升家族地位',
        'profile': FamilyProfile(
            economic_tier='富裕',
            parental_background=['legal', 'finance'],
            career_priority='社会地位',
            risk_tolerance='激进',
            family_support_years=15,
            first_gen_college=False,
            postgrad_willing='考博',
            overseas_plan='研究生出国',
        ),
    },
    {
        'id': 'S7',
        'label': '贫困·短支撑·想学临床医',
        'desc':  '西部贫困家庭，家里只能支撑4年，但学生坚持想学临床',
        'profile': FamilyProfile(
            economic_tier='贫困',
            parental_background=[],
            career_priority='社会地位',
            risk_tolerance='稳健',
            family_support_years=4,
            first_gen_college=True,
            postgrad_willing='视情况',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S8',
        'label': '工薪·理科强·考博意愿',
        'desc':  '江苏工薪家庭，数学物理成绩优异，有志于学术研究',
        'profile': FamilyProfile(
            economic_tier='工薪',
            parental_background=[],
            career_priority='个人发展',
            risk_tolerance='稳健',
            family_support_years=7,
            first_gen_college=False,
            postgrad_willing='考博',
            overseas_plan='无计划',
        ),
    },
    {
        'id': 'S9',
        'label': '工薪·本科出国·经济矛盾',
        'desc':  '河南工薪家庭，父母希望孩子出国，但经济条件有限',
        'profile': FamilyProfile(
            economic_tier='工薪',
            parental_background=[],
            career_priority='未确定',
            risk_tolerance='稳健',
            family_support_years=6,
            first_gen_college=False,
            postgrad_willing='否',
            overseas_plan='本科出国',
        ),
    },
    {
        'id': 'S10',
        'label': '中产·金融背景·研究生出国',
        'desc':  '浙江中产，父亲银行工作，计划国内本科后申请海外金融硕士',
        'profile': FamilyProfile(
            economic_tier='中产',
            parental_background=['finance'],
            career_priority='收入最大化',
            risk_tolerance='激进',
            family_support_years=10,
            first_gen_college=False,
            postgrad_willing='考研',
            overseas_plan='研究生出国',
        ),
    },
]


# ── 运行 & 输出 ────────────────────────────────────────────────────────────────

SEP = '═' * 68

def run():
    for sc in SCENARIOS:
        fp  = sc['profile']
        ao  = advisor.advise(fp, has_major_keywords=False)

        print(f'\n{SEP}')
        print(f"  {sc['id']}  {sc['label']}")
        print(f"  {sc['desc']}")
        print(SEP)

        # Profile summary
        pb = '、'.join(fp.parental_background) or '无'
        print(f"  经济:{fp.economic_tier}  父母背景:{pb}  目标:{fp.career_priority}")
        print(f"  风险:{fp.risk_tolerance}  支撑:{fp.family_support_years}年  "
              f"第一代:{fp.first_gen_college}  读研:{fp.postgrad_willing}  出国:{fp.overseas_plan}")

        # Recommended + cautioned
        top = [a for a in ao.major_advice if a.recommendation in ('推荐', '可考虑')][:4]
        bad = [a for a in ao.major_advice if a.recommendation == '不建议']
        cau = [a for a in ao.major_advice if a.recommendation == '谨慎']

        print(f'\n  ┌─ 推荐/可考虑 ({len([a for a in ao.major_advice if a.recommendation in ("推荐","可考虑")])}个)')
        for a in top:
            r0 = a.reasons[0][:42] if a.reasons else ''
            print(f'  │  [{a.recommendation:4s}] {a.major_name:<20} {a.fit_score:.3f}  {r0}')

        if bad:
            bad_names = ' / '.join(a.major_name for a in bad[:3])
            print(f'  ├─ 不建议: {bad_names}')
        if cau:
            cau_names = ' / '.join(a.major_name for a in cau[:3])
            print(f'  ├─ 谨慎:   {cau_names}')

        # Weights & slots
        print(f'\n  权重: tier={ao.w_tier:.2f}  city={ao.w_city:.2f}  major={ao.w_major:.2f}')
        print(f'  志愿: 冲={ao.chong_target:.0%}  稳={1-ao.chong_target-ao.bao_target:.0%}  保={ao.bao_target:.0%}')

        # Flags
        if ao.key_flags:
            flag_str = '  '.join(ao.key_flags)
            print(f'  标记: {flag_str}')

        # Narrative
        print()
        for line in ao.narrative.split('\n'):
            print(f'  {line}')

    print(f'\n{SEP}')
    print(f'  共 {len(SCENARIOS)} 个场景')
    print(SEP)


if __name__ == '__main__':
    run()

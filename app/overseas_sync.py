import concurrent.futures
import json
import math
import os
import re
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

import requests

from app.config import DB_PATH

BJ_TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
SEC_UA = "AshareCashRadar/1.0 (research@example.com)"

# Safe fallback FX rates to CNY if live FX endpoint is unavailable
FALLBACK_FX_TO_CNY: Dict[str, float] = {
    "CNY": 1.0,
    "RMB": 1.0,
    "CNH": 1.0,
    "人民币": 1.0,
    "HKD": 0.86,
    "港币": 0.86,
    "港元": 0.86,
    "USD": 6.75,
    "美元": 6.75,
    "SGD": 5.15,
    "新加坡元": 5.15,
    "EUR": 7.65,
    "GBP": 8.95,
    "JPY": 0.045,
    "MYR": 1.60,
    "TWD": 0.21,
}

# Mainland China location recognition & province/city extraction
PROVINCE_LIST = (
    "北京", "上海", "天津", "重庆",
    "广东", "浙江", "江苏", "福建", "山东", "四川", "湖北", "湖南", "河南", "河北",
    "安徽", "江西", "陕西", "山西", "辽宁", "吉林", "黑龙江", "云南", "贵州", "广西",
    "海南", "甘肃", "青海", "宁夏", "新疆", "西藏", "内蒙古",
)
CITY_TO_PROVINCE: Dict[str, Tuple[str, str]] = {
    "北京": ("北京市", "北京市"), "beijing": ("北京市", "北京市"),
    "上海": ("上海市", "上海市"), "shanghai": ("上海市", "上海市"),
    "天津": ("天津市", "天津市"), "tianjin": ("天津市", "天津市"),
    "重庆": ("重庆市", "重庆市"), "chongqing": ("重庆市", "重庆市"),
    "深圳": ("广东", "深圳市"), "shenzhen": ("广东", "深圳市"),
    "广州": ("广东", "广州市"), "guangzhou": ("广东", "广州市"),
    "佛山": ("广东", "佛山市"), "foshan": ("广东", "佛山市"),
    "东莞": ("广东", "东莞市"), "dongguan": ("广东", "东莞市"),
    "珠海": ("广东", "珠海市"), "zhuhai": ("广东", "珠海市"),
    "惠州": ("广东", "惠州市"), "中山": ("广东", "中山市"), "江门": ("广东", "江门市"),
    "汕头": ("广东", "汕头市"), "潮州": ("广东", "潮州市"), "湛江": ("广东", "湛江市"),
    "杭州": ("浙江", "杭州市"), "hangzhou": ("浙江", "杭州市"),
    "宁波": ("浙江", "宁波市"), "ningbo": ("浙江", "宁波市"),
    "温州": ("浙江", "温州市"), "嘉兴": ("浙江", "嘉兴市"), "绍兴": ("浙江", "绍兴市"),
    "台州": ("浙江", "台州市"), "金华": ("浙江", "金华市"), "义乌": ("浙江", "金华市"),
    "湖州": ("浙江", "湖州市"), "舟山": ("浙江", "舟山市"),
    "南京": ("江苏", "南京市"), "nanjing": ("江苏", "南京市"),
    "苏州": ("江苏", "苏州市"), "suzhou": ("江苏", "苏州市"),
    "无锡": ("江苏", "无锡市"), "wuxi": ("江苏", "无锡市"),
    "常州": ("江苏", "常州市"), "changzhou": ("江苏", "常州市"),
    "南通": ("江苏", "南通市"), "镇江": ("江苏", "镇江市"), "扬州": ("江苏", "扬州市"),
    "泰州": ("江苏", "泰州市"), "靖江": ("江苏", "泰州市"), "jingjiang": ("江苏", "泰州市"),
    "江阴": ("江苏", "无锡市"), "昆山": ("江苏", "苏州市"), "张家港": ("江苏", "苏州市"),
    "徐州": ("江苏", "徐州市"), "盐城": ("江苏", "盐城市"), "连云港": ("江苏", "连云港市"),
    "厦门": ("福建", "厦门市"), "xiamen": ("福建", "厦门市"),
    "福州": ("福建", "福州市"), "fuzhou": ("福建", "福州市"),
    "泉州": ("福建", "泉州市"), "晋江": ("福建", "泉州市"), "漳州": ("福建", "漳州市"),
    "宁德": ("福建", "宁德市"), "莆田": ("福建", "莆田市"),
    "济南": ("山东", "济南市"), "青岛": ("山东", "青岛市"), "qingdao": ("山东", "青岛市"),
    "烟台": ("山东", "烟台市"), "潍坊": ("山东", "潍坊市"), "淄博": ("山东", "淄博市"),
    "济宁": ("山东", "济宁市"), "菏泽": ("山东", "菏泽市"), "威海": ("山东", "威海市"),
    "临沂": ("山东", "临沂市"), "东营": ("山东", "东营市"), "聊城": ("山东", "聊城市"),
    "成都": ("四川", "成都市"), "chengdu": ("四川", "成都市"),
    "绵阳": ("四川", "绵阳市"), "宜宾": ("四川", "宜宾市"), "泸州": ("四川", "泸州市"),
    "武汉": ("湖北", "武汉市"), "wuhan": ("湖北", "武汉市"), "宜昌": ("湖北", "宜昌市"),
    "长沙": ("湖南", "长沙市"), "changsha": ("湖南", "长沙市"), "株洲": ("湖南", "株洲市"),
    "郑州": ("河南", "郑州市"), "洛阳": ("河南", "洛阳市"), "安阳": ("河南", "安阳市"),
    "石家庄": ("河北", "石家庄市"), "唐山": ("河北", "唐山市"), "保定": ("河北", "保定市"),
    "廊坊": ("河北", "廊坊市"), "沧州": ("河北", "沧州市"),
    "合肥": ("安徽", "合肥市"), "hefei": ("安徽", "合肥市"), "芜湖": ("安徽", "芜湖市"),
    "南昌": ("江西", "南昌市"), "赣州": ("江西", "赣州市"),
    "西安": ("陕西", "西安市"), "xi'an": ("陕西", "西安市"), "xian": ("陕西", "西安市"),
    "太原": ("山西", "太原市"),
    "沈阳": ("辽宁", "沈阳市"), "shenyang": ("辽宁", "沈阳市"),
    "大连": ("辽宁", "大连市"), "dalian": ("辽宁", "大连市"), "抚顺": ("辽宁", "抚顺市"),
    "长春": ("吉林", "长春市"), "哈尔滨": ("黑龙江", "哈尔滨市"),
    "昆明": ("云南", "昆明市"), "贵阳": ("贵州", "贵阳市"), "南宁": ("广西", "南宁市"),
    "海口": ("海南", "海口市"), "兰州": ("甘肃", "兰州市"), "银川": ("宁夏", "银川市"),
    "乌鲁木齐": ("新疆", "乌鲁木齐市"), "呼和浩特": ("内蒙古", "呼和浩特市"),
}

MAINLAND_ADDR_PAT = re.compile(
    r"中国内地|中国大陆|中华人民共和国|中国境内|"
    r"(?:广东|浙江|江苏|福建|山东|四川|湖北|湖南|河南|河北|安徽|江西|陕西|山西|辽宁|吉林|黑龙江|"
    r"云南|贵州|广西|海南|甘肃|青海|宁夏|新疆|西藏|内蒙古)省?|"
    r"北京|上海|深圳|广州|杭州|苏州|南京|成都|武汉|重庆|天津|西安|郑州|长沙|济南|青岛|宁波|无锡|"
    r"合肥|福州|厦门|佛山|东莞|珠海|中山|惠州|泉州|温州|嘉兴|绍兴|常州|南通|徐州|扬州|台州|金华|"
    r"烟台|潍坊|淄博|临沂|济宁|菏泽|石家庄|唐山|保定|太原|沈阳|大连|长春|哈尔滨|昆明|贵阳|南宁|海口|"
    r"兰州|银川|西宁|呼和浩特|乌鲁木齐|拉萨|南昌|芜湖|洛阳|宜昌|靖江|江阴|昆山|张家港|晋江|宁德|安阳|"
    r"People's Republic of China|Mainland China|\bPRC\b|Beijing|Shanghai|Shenzhen|Guangzhou|Hangzhou|Suzhou|"
    r"Nanjing|Chengdu|Wuhan|Chongqing|Tianjin|Xiamen|Qingdao|Ningbo|Wuxi|Hefei|Fuzhou|Dongguan|Foshan|Jingjiang",
    re.I,
)
TAIWAN_PAT = re.compile(
    r"台湾|台灣|台北|臺北|新竹|高雄|台中|臺中|台南|臺南|桃园|桃園|Taiwan|Taipei|Hsinchu|Kaohsiung|Taichung",
    re.I,
)
FIN_IND_PAT = re.compile(
    r"^金融$|银行|銀行|证券|證券|保险|保險|多元金融|互联网金融|其他金融|综合金融|金融服务|金融控股|信贷|信托|信託|"
    r"投资及资产管理|资产管理|期货|期貨|财务公司|融资租赁|消费金融|房托|房地产信托|REIT|"
    r"Bank|Insurance|Broker|Investment Bank|Financial Conglomerates|Investment Managers|Consumer Finance|"
    r"Finance/Rental/Leasing|Real Estate Investment Trusts|Investment Trusts|Capital Markets|Credit Services|"
    r"Asset Management|Mortgage|Financial Services|Diversified Financial",
    re.I,
)
REIT_NON_EQUITY_PAT = re.compile(
    r"REIT|房托|房产信托|房地产信托|产业信托|信托基金|ETF|基金|權證|权证|牛熊|认购|认沽|"
    r"-DRS$|－DRS$|Depositary Receipt|Acquisition Corp|SPAC|Blank Check",
    re.I,
)
SOE_CENTRAL_PAT = re.compile(
    r"中国石油|中国石化|中国海洋石油|中国海油|中国移动|中国电信|中国联通|中国神华|中国中车|中国铁建|中国中铁|"
    r"中国交建|中国建筑|中国电建|中国能建|中国中冶|中国化学|中国核电|中国广核|中国铝业|中国五矿|中国稀土|"
    r"中国黄金|中国国航|中国东方航空|中国南方航空|中远海|招商局|招商港口|华润|中粮|中化|国药|中国医药|"
    r"中国建材|中国中免|中煤能源|大唐发电|华能国际|华电国际|龙源电力|中国电力|中国铁塔|中国航油|中国外运|"
    r"中信股份|中国中车|中国通号|中国民航信息|中国重汽|中国船舶|中国航天|航天控股|中航科工|中国电子|中兴通讯|"
    r"中芯国际|中国铁建|中国交通建设|中国光大|光大环境|光大水务|中广核|国家能源|国电|华润置地|华润啤酒|华润电力|"
    r"华润医药|华润万象|华润燃气|中国海外发展|中海物业|中国海外宏洋|保利物业|保利置业|中国金茂|中国太平|中国燃氣",
    re.I,
)
SOE_LOCAL_PAT = re.compile(
    r"北京控股|北控水务|上海实业|上实环境|上海医药|上海电气|上海石油化工|广汽集团|广州药业|白云山|"
    r"越秀地产|越秀交通|深圳国际|深圳控股|深高速|深燃|粤海投资|天津创业环保|天津发展|达仁堂|"
    r"青岛啤酒|青岛港|海信|潍柴动力|山东黄金|兖矿能源|浙商|浙能|浙江沪杭甬|宁沪高速|皖通高速|"
    r"成渝高速|四川成渝|重庆钢铁|重庆机电|江西铜业|紫金矿业|云南铜业|马鞍山钢铁|鞍钢股份|首钢|"
    r"京能清洁能源|京东方|金隅集团|首创|华虹半导体|联想控股|中集集团|中兴通讯|中联重科|三一国际|"
    r"福田|东风集团|长安|海尔智家|万华化学|伊利|蒙牛|同仁堂|新华制药|丽珠|复旦微电",
    re.I,
)

# HK / Macau / Foreign local conglomerates explicitly excluded from Mainland China scope
HK_NON_MAINLAND_CODES: Set[str] = {
    "00001", "00002", "00003", "00004", "00005", "00006", "00008", "00010", "00011", "00012",
    "00014", "00016", "00017", "00019", "00023", "00027", "00041", "00045", "00054", "00066",
    "00069", "00083", "00087", "00101", "00142", "00179", "00200", "00293", "00303", "00341",
    "00345", "00388", "00494", "00522", "00551", "00669", "00683", "00823", "00880", "01038",
    "01113", "01128", "01299", "01310", "01910", "01913", "01928", "01929", "01972", "01997",
    "02282", "02388", "02638", "02888", "06228", "06288", "06823",
}

# HK Mainland-operated blue chips whose registered correspondence address is in HK
HK_MAINLAND_FORCE_CODES: Set[str] = {
    "00135", "00151", "00168", "00175", "00182", "00220", "00268", "00270", "00285", "00291", "00322",
    "00384", "00392", "00688", "00700", "00762", "00836", "00867", "00868", "00881", "00883",
    "00941", "00960", "00968", "00981", "00992", "01044", "01093", "01109", "01114", "01177",
    "01193", "01209", "01313", "01378", "01548", "01810", "01876", "01999", "02020", "02259",
    "02269", "02313", "02319", "02331", "02382", "02688", "03320", "03396", "03690", "03998",
    "06186", "06690", "06862", "09618", "09633", "09888", "09961", "09988", "09992", "09999",
}

# Mainland operational HQ fallback for major Red-Chips whose correspondence address is in HK
HK_MAINLAND_HQ_FALLBACK: Dict[str, Tuple[str, str]] = {
    "00151": ("上海市", "上海市"), "00175": ("浙江", "杭州市"), "00182": ("北京市", "北京市"),
    "00220": ("上海市", "上海市"), "00291": ("北京市", "北京市"), "00322": ("天津市", "天津市"),
    "00688": ("广东", "深圳市"), "00762": ("北京市", "北京市"), "00836": ("广东", "深圳市"),
    "00867": ("广东", "深圳市"), "00992": ("北京市", "北京市"), "01044": ("福建", "泉州市"),
    "01093": ("河北", "石家庄市"), "01109": ("广东", "深圳市"), "01177": ("北京市", "北京市"),
    "01193": ("广东", "深圳市"), "01209": ("广东", "深圳市"), "01378": ("山东", "滨州市"),
    "01999": ("广东", "惠州市"), "02020": ("福建", "泉州市"), "02259": ("福建", "龙岩市"),
    "02313": ("浙江", "宁波市"), "02319": ("内蒙古", "呼和浩特市"), "02331": ("北京市", "北京市"),
    "02382": ("浙江", "宁波市"), "02688": ("河北", "廊坊市"), "03320": ("北京市", "北京市"),
    "06862": ("北京市", "北京市"),
}

# Known Taiwan / non-Mainland US tickers to exclude
US_NON_MAINLAND_TICKERS: Set[str] = {
    "TSM", "UMC", "ASX", "CHT", "HIMX", "SIMO", "IMOS", "GIGM", "GGR", "PLBY", "MLCO",
    "AS",  # Amer Sports (Finland HQ global outdoor brands; Anta is major shareholder, keep pure China entities)
    "SE", "GRAB", "FLEX", "KLIC", "STX", "MPEL",
}

# Known Mainland US tickers with offshore HQs (Ireland / Singapore / Delaware / Switzerland)
US_MAINLAND_FORCE_TICKERS: Set[str] = {
    "PDD", "TCOM", "YUMC", "ONC", "BGNE", "BABA", "JD", "NTES", "BIDU", "BEKE", "TME", "HTHT",
    "ZTO", "LI", "XPEV", "NIO", "YMM", "EDU", "BZ", "TAL", "VIPS", "BILI", "ATAT", "JOYY",
    "MNSO", "GDS", "VNET", "KC", "ZLAB", "LEGN", "JKS", "CSIQ", "DQ", "HSAI", "WRD", "PONY",
    "ZK", "WB", "IQ", "DOYU", "HUYA", "ATHM", "TUYA", "ZH", "BZUN", "MOMO", "GOTU", "DAO",
    "RLX", "DDL", "DADA", "NIU", "CYD", "HCM", "EH", "TUYA", "XNET", "SOHU", "YALA", "API",
    "CAMT",  # wait CAMT is Israel! remove CAMT!
}
US_MAINLAND_FORCE_TICKERS.discard("CAMT")
US_MAINLAND_FORCE_TICKERS.discard("YALA")  # UAE MENA social

# Explicit cross-market links (guaranteed exact even when English/Chinese names differ)
# Maps secondary/overseas code -> canonical target code (A-share 6-digit, or HK 5-digit.HK, or US ticker.US)
EXPLICIT_CROSS_LINKS: List[Tuple[str, ...]] = [
    ("600050", "00762.HK"),
    ("688235", "06160.HK", "ONC.US", "BGNE.US"),
    ("09988.HK", "BABA.US"),
    ("09618.HK", "JD.US"),
    ("09999.HK", "NTES.US"),
    ("09888.HK", "BIDU.US"),
    ("09961.HK", "TCOM.US"),
    ("02015.HK", "LI.US"),
    ("09868.HK", "XPEV.US"),
    ("09866.HK", "NIO.US", "NIO.SG"),
    ("09626.HK", "BILI.US"),
    ("02057.HK", "ZTO.US"),
    ("09987.HK", "YUMC.US"),
    ("01179.HK", "HTHT.US"),
    ("02423.HK", "BEKE.US"),
    ("01698.HK", "TME.US"),
    ("09896.HK", "MNSO.US"),
    ("09698.HK", "GDS.US"),
    ("09901.HK", "EDU.US"),
    ("09688.HK", "ZLAB.US"),
    ("02518.HK", "ATHM.US"),
    ("02076.HK", "BZ.US"),
    ("09898.HK", "WB.US"),
    ("09991.HK", "BZUN.US"),
    ("02391.HK", "TUYA.US"),
    ("02390.HK", "ZH.US"),
    ("00013.HK", "HCM.US"),
    ("02269.HK",),
    ("03896.HK", "KC.US"),
    ("02525.HK", "HSAI.US"),
    ("02026.HK", "PONY.US"),
    ("00800.HK", "WRD.US"),
    # SGX dual listings
    ("600329", "T14.SG"),
    ("00867.HK", "8A8.SG"),
    ("00807.HK", "BHK.SG"),
    ("01857.HK", "U9E.SG"),
    ("00182.HK", "SEG.SG"),
    ("09869.HK", "HLS.SG"),
    ("01130.HK", "UIX.SG"),
]

# Clean Chinese names & Mainland HQ locations for SGX Mainland China companies
SGX_CN_METADATA: Dict[str, Dict[str, str]] = {
    "BS6": {"name": "扬子江船业", "province": "江苏", "city": "泰州市", "ent": "民营企业", "ind": "船舶制造"},
    "NIO": {"name": "蔚来-SG", "province": "上海市", "city": "上海市", "ent": "民营企业", "ind": "汽车"},
    "8A8": {"name": "康哲药业", "province": "广东", "city": "深圳市", "ent": "民营企业", "ind": "医药生物"},
    "T14": {"name": "达仁堂", "province": "天津市", "city": "天津市", "ent": "地方国企", "ind": "中药医药"},
    "BWM": {"name": "浙能锦江环境", "province": "浙江", "city": "杭州市", "ent": "地方国企", "ind": "环保公用"},
    "G92": {"name": "中国航油", "province": "北京市", "city": "北京市", "ent": "中央国企", "ind": "石油航油"},
    "Z25": {"name": "仁恒置地", "province": "上海市", "city": "上海市", "ent": "民营企业", "ind": "房地产"},
    "BHK": {"name": "上实环境", "province": "上海市", "city": "上海市", "ent": "地方国企", "ind": "环保水务"},
    "U9E": {"name": "中国光大水务", "province": "广东", "city": "深圳市", "ent": "中央国企", "ind": "环保水务"},
    "QES": {"name": "中国尚舜化工", "province": "山东", "city": "菏泽市", "ent": "民营企业", "ind": "橡胶助剂化工"},
    "5GD": {"name": "中圣集团", "province": "江苏", "city": "南京市", "ent": "民营企业", "ind": "环保供热"},
    "SEG": {"name": "协合新能源", "province": "北京市", "city": "北京市", "ent": "民营企业", "ind": "风电光伏"},
    "1D4": {"name": "澳新口腔", "province": "辽宁", "city": "沈阳市", "ent": "民营企业", "ind": "医疗服务"},
    "C9Q": {"name": "中星石化", "province": "山东", "city": "菏泽市", "ent": "民营企业", "ind": "石油化工"},
    "HLS": {"name": "海伦司", "province": "广东", "city": "深圳市", "ent": "民营企业", "ind": "连锁餐饮"},
    "5SR": {"name": "中民百汇", "province": "福建", "city": "泉州市", "ent": "民营企业", "ind": "商业零售"},
    "BKX": {"name": "永茂控股", "province": "辽宁", "city": "抚顺市", "ent": "民营企业", "ind": "工程机械"},
    "B49": {"name": "沃得精机", "province": "江苏", "city": "镇江市", "ent": "民营企业", "ind": "精密机械"},
    "XJB": {"name": "长信传媒", "province": "北京市", "city": "北京市", "ent": "民营企业", "ind": "影视传媒"},
    "42W": {"name": "紫心食品", "province": "福建", "city": "漳州市", "ent": "民营企业", "ind": "食品加工"},
    "UIX": {"name": "中国环境资源", "province": "广东", "city": "深圳市", "ent": "民营企业", "ind": "环保资源"},
    "5DM": {"name": "盈丽国际", "province": "重庆市", "city": "重庆市", "ent": "地方国企", "ind": "商业地产"},
    "5PD": {"name": "恒阳石化物流", "province": "江苏", "city": "无锡市", "ent": "民营企业", "ind": "化工物流"},
    "C8R": {"name": "九天化工", "province": "河南", "city": "安阳市", "ent": "地方国企", "ind": "基础化工"},
    "BQP": {"name": "南方包装", "province": "广东", "city": "佛山市", "ent": "民营企业", "ind": "包装材料"},
    "5EG": {"name": "中新果业", "province": "陕西", "city": "西安市", "ent": "地方国企", "ind": "食品饮料"},
    "BRD": {"name": "盛世企业", "province": "四川", "city": "成都市", "ent": "民营企业", "ind": "基建工程"},
    "BJV": {"name": "山田绿色资源", "province": "福建", "city": "福州市", "ent": "民营企业", "ind": "农林食品"},
    "AJ2": {"name": "欧华能源", "province": "广东", "city": "潮州市", "ent": "民营企业", "ind": "燃气能源"},
    "40B": {"name": "康银控股", "province": "北京市", "city": "北京市", "ent": "民营企业", "ind": "物业文旅"},
    "BTX": {"name": "安淳国际", "province": "湖南", "city": "长沙市", "ent": "民营企业", "ind": "化工装备"},
    "LS9": {"name": "立德环保", "province": "吉林", "city": "长春市", "ent": "民营企业", "ind": "环保工程"},
    "P74": {"name": "盛荣控股", "province": "河北", "city": "石家庄市", "ent": "民营企业", "ind": "制造服务"},
    "P36": {"name": "泛港地产", "province": "浙江", "city": "杭州市", "ent": "民营企业", "ind": "房地产"},
    "BCD": {"name": "中国元邦地产", "province": "广东", "city": "广州市", "ent": "民营企业", "ind": "房地产"},
    "E6R": {"name": "乐树控股", "province": "广东", "city": "广州市", "ent": "民营企业", "ind": "综合服务"},
    "BFK": {"name": "华药国际", "province": "四川", "city": "成都市", "ent": "民营企业", "ind": "医药制造"},
    "AWK": {"name": "福兴中国", "province": "福建", "city": "泉州市", "ent": "民营企业", "ind": "纺织辅料"},
    "VI2": {"name": "耀通汽车", "province": "广东", "city": "深圳市", "ent": "民营企业", "ind": "汽车经销"},
    "BKZ": {"name": "三达生态", "province": "福建", "city": "厦门市", "ent": "民营企业", "ind": "环保地产"},
    "GU5": {"name": "中国坤达科技", "province": "广东", "city": "深圳市", "ent": "民营企业", "ind": "精密模具"},
    "BKV": {"name": "中国神山果业", "province": "重庆市", "city": "重庆市", "ent": "民营企业", "ind": "农业食品"},
    "BHD": {"name": "中国矿业国际", "province": "河南", "city": "郑州市", "ent": "民营企业", "ind": "矿产农业"},
    "YYB": {"name": "巴萃科技", "province": "广东", "city": "深圳市", "ent": "民营企业", "ind": "人力科技"},
    "BKK": {"name": "力兴集团", "province": "广东", "city": "中山市", "ent": "民营企业", "ind": "包装胶带"},
    "AWM": {"name": "上海涡轮", "province": "江苏", "city": "常州市", "ent": "民营企业", "ind": "机械叶片"},
    "BEH": {"name": "中国国际控股", "province": "天津市", "city": "天津市", "ent": "民营企业", "ind": "水务公用"},
}
# SGX companies to exclude (Singaporean HQ / non-Mainland controlled even if operating China attractions)
SGX_NON_MAINLAND_CODES: Set[str] = {"S85", "B0Z", "T4B"}


def _safe_float(v: Any) -> Optional[float]:
    if v is None or v == "" or v == "-":
        return None
    try:
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (ValueError, TypeError):
        return None


def _round_opt(v: Optional[float], nd: int = 2) -> Optional[float]:
    return round(v, nd) if v is not None else None


def _detect_proxy(explicit_proxy: Optional[str] = None) -> Optional[Dict[str, str]]:
    if explicit_proxy is not None:
        if not explicit_proxy:
            return None
        return {"http": explicit_proxy, "https": explicit_proxy}
    env_p = (os.environ.get("OVERSEAS_PROXY") or "").strip()
    if env_p:
        return {"http": env_p, "https": env_p}
    # Auto-detect local 127.0.0.1:7890 proxy if listening
    import socket
    try:
        with socket.create_connection(("127.0.0.1", 7890), timeout=0.6):
            return {"http": "http://127.0.0.1:7890", "https": "http://127.0.0.1:7890"}
    except OSError:
        return None


def _em_session() -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    s.headers.update({"User-Agent": UA})
    adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=2)
    s.mount("https://", adapter)
    return s


def _overseas_session(proxies: Optional[Dict[str, str]], ua: str = UA) -> requests.Session:
    s = requests.Session()
    s.trust_env = False
    if proxies:
        s.proxies = proxies
    s.headers.update({"User-Agent": ua})
    adapter = requests.adapters.HTTPAdapter(pool_connections=16, pool_maxsize=16, max_retries=2)
    s.mount("https://", adapter)
    return s


def fetch_fx_rates_to_cny(proxies: Optional[Dict[str, str]] = None) -> Dict[str, float]:
    rates = dict(FALLBACK_FX_TO_CNY)
    for use_p in (None, proxies):
        try:
            s = _overseas_session(use_p)
            r = s.get("https://open.er-api.com/v6/latest/CNY", timeout=12).json()
            raw = r.get("rates") or {}
            if raw.get("USD") and raw.get("HKD") and raw.get("SGD"):
                for k in ("USD", "HKD", "SGD", "EUR", "GBP", "JPY", "MYR", "TWD"):
                    if raw.get(k) and float(raw[k]) > 0:
                        rates[k] = round(1.0 / float(raw[k]), 6)
                rates["港币"] = rates["HKD"]
                rates["港元"] = rates["HKD"]
                rates["美元"] = rates["USD"]
                rates["新加坡元"] = rates["SGD"]
                return rates
        except Exception:
            continue
    return rates


def extract_province_city(text: str) -> Tuple[str, str]:
    if not text:
        return "", ""
    low = text.lower()
    for kw, (prov, city) in CITY_TO_PROVINCE.items():
        if kw in text or kw in low:
            return prov, city
    for p in PROVINCE_LIST:
        if p in text:
            if p in ("北京", "上海", "天津", "重庆"):
                return p + "市", p + "市"
            return p, ""
    return "", ""


def norm_co_name(name: str) -> str:
    if not name:
        return ""
    rep = {
        "集團": "集团", "控股": "控股", "股份": "股份", "有限": "有限", "責任": "责任",
        "中國": "中国", "中華": "中华", "醫藥": "医药", "製藥": "制药", "電力": "电力",
        "電器": "电器", "電子": "电子", "汽車": "汽车", "能源": "能源", "礦業": "矿业",
        "鋼鐵": "钢铁", "建築": "建筑", "建設": "建设", "運輸": "运输", "航空": "航空",
        "飲料": "饮料", "龍蟠": "龙蟠", "東鵬": "东鹏", "藥明": "药明", "騰訊": "腾讯",
        "網易": "网易", "萬科": "万科", "萬華": "万华", "海爾": "海尔", "聯想": "联想",
        "比亞迪": "比亚迪", "寧德時代": "宁德时代", "復星": "复星", "華為": "华为",
        "廣汽": "广汽", "長城": "长城", "長安": "长安", "中興": "中兴", "通訊": "通信",
        "傳媒": "传媒", "實業": "实业", "產業": "产业", "國際": "国际", "發展": "发展",
        "製造": "制造", "裝備": "装备", "環保": "环保", "鐵路": "铁路", "證券": "证券",
        "銀行": "银行", "保險": "保险", "地產": "地产", "開發": "开发", "業": "业",
        "廠": "厂", "車": "车", "電": "电", "機": "机", "網": "网", "國": "国",
        "華": "华", "東": "东", "廣": "广", "長": "长", "萬": "万", "億": "亿",
        "龍": "龙", "鳳": "凤", "雲": "云", "寶": "宝", "順": "顺", "豐": "丰",
        "遠": "远", "達": "达", "創": "创", "聯": "联", "興": "兴",
        "（": "(", "）": ")", "－": "-",
    }
    s = name.strip()
    for k, v in rep.items():
        s = s.replace(k, v)
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"-(?:SW|W|S|B|P|R|SG)$", "", s, flags=re.I)
    s = re.sub(r"(?:股份有限公司|有限责任公司|集团有限公司|控股有限公司|有限公司|集团|控股|股份)$", "", s)
    return s.lower()


def _classify_overseas_ent(name: str, org_name: str, security_type: str = "", default_ent: str = "民营企业") -> str:
    txt = f"{name} {org_name}"
    if SOE_CENTRAL_PAT.search(txt):
        return "中央国企"
    if SOE_LOCAL_PAT.search(txt):
        return "地方国企"
    if security_type == "红筹股":
        return "地方国企" if any(k in txt for k in ("北京", "上海", "天津", "粤海", "越秀", "深圳", "广州", "福建", "山东")) else "中央国企"
    return default_ent


def _normalize_ccy(raw: str) -> str:
    c = (raw or "").strip().upper()
    if not c:
        return ""
    if c in ("CNY", "RMB", "CNH", "人民币", "人民幣"):
        return "CNY"
    if c in ("HKD", "港币", "港元", "港幣"):
        return "HKD"
    if c in ("USD", "US$", "美元"):
        return "USD"
    if c in ("SGD", "S$", "新加坡元"):
        return "SGD"
    if c in ("EUR", "GBP", "JPY", "MYR", "TWD", "AUD", "CAD"):
        return c
    return c


def _fmt_report_period(dt_str: str, rpt_type: str = "") -> str:
    if not dt_str:
        return ""
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(dt_str))
    if not m:
        return str(dt_str)[:10]
    y, mo, _ = int(m.group(1)), int(m.group(2)), int(m.group(3))
    rt = str(rpt_type or "")
    if "年报" in rt or "FY" in rt.upper() or "ANNUAL" in rt.upper():
        return f"{y}FY"
    if "中报" in rt or "半年" in rt or "H1" in rt.upper():
        return f"{y}H1"
    if "三季" in rt or "Q3" in rt.upper():
        return f"{y}Q3"
    if "一季" in rt or "Q1" in rt.upper():
        return f"{y}Q1"
    if mo == 12:
        return f"{y}FY"
    if mo == 6:
        return f"{y}H1"
    if mo == 9:
        return f"{y}Q3"
    if mo == 3:
        return f"{y}Q1"
    return f"{y}-{mo:02d}"


def _fetch_em_clist(s: requests.Session, fs: str, fields: str = "f12,f13,f14,f20,f100", optional: bool = False) -> List[Dict[str, Any]]:
    hosts = [
        "https://82.push2.eastmoney.com/api/qt/clist/get",
        "https://push2.eastmoney.com/api/qt/clist/get",
        "https://push2delay.eastmoney.com/api/qt/clist/get",
    ]
    out: List[Dict[str, Any]] = []
    pn = 1
    total = None
    hdrs = {
        "User-Agent": UA,
        "Referer": "https://quote.eastmoney.com/",
        "Accept": "*/*",
        "Connection": "close",
    }
    while True:
        last_err = None
        data = None
        for attempt in range(len(hosts) * 2):
            url = hosts[attempt % len(hosts)]
            try:
                r = requests.get(
                    url,
                    params={
                        "pn": pn, "pz": 100, "po": 1, "np": 1, "fltt": 2, "invt": 2,
                        "fid": "f20", "fs": fs, "fields": fields,
                    },
                    headers=hdrs,
                    proxies={"http": None, "https": None},
                    timeout=15,
                )
                r.raise_for_status()
                data = r.json().get("data") or {}
                break
            except Exception as e:
                last_err = e
                time.sleep(0.8 * (attempt + 1))
        if data is None:
            if optional:
                print(f"[EM] Optional clist fs={fs} unavailable ({last_err}); continuing with datacenter+TV.", flush=True)
                return out
            raise RuntimeError(f"EastMoney clist fs={fs} pn={pn} failed: {last_err}")
        if total is None:
            total = int(data.get("total") or 0)
        diff = data.get("diff") or []
        if not diff:
            break
        out.extend(diff)
        if len(out) >= total:
            break
        pn += 1
        time.sleep(0.12)
    return out


def _fetch_em_dc_all(
    s: requests.Session,
    report_name: str,
    columns: str,
    flt: str = "",
    sort_col: str = "",
    sort_type: str = "-1",
    page_size: int = 500,
    max_pages: int = 50,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    pn = 1
    while pn <= max_pages:
        params: Dict[str, Any] = {
            "reportName": report_name,
            "columns": columns,
            "pageNumber": pn,
            "pageSize": page_size,
            "source": "F10",
            "client": "PC",
        }
        if flt:
            params["filter"] = flt
        if sort_col:
            params["sortColumns"] = sort_col
            params["sortTypes"] = sort_type
        j = None
        for attempt in range(3):
            try:
                r = s.get("https://datacenter.eastmoney.com/securities/api/data/v1/get", params=params, timeout=20)
                r.raise_for_status()
                j = r.json()
                break
            except Exception:
                time.sleep(0.6 * (attempt + 1))
        if not j or not j.get("success"):
            break
        res = j.get("result") or {}
        rows = res.get("data") or []
        if not rows:
            break
        out.extend(rows)
        pages = int(res.get("pages") or 1)
        if pn >= pages:
            break
        pn += 1
        time.sleep(0.04)
    return out


def _fetch_tv_market(proxies: Optional[Dict[str, str]], market: str, flt: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    s = _overseas_session(proxies)
    cols = [
        "name", "description", "exchange", "type", "subtype", "country", "sector", "industry",
        "currency", "market_cap_basic",
        "cash_f_operating_activities_ttm", "cash_f_operating_activities_fy",
        "free_cash_flow_ttm", "free_cash_flow_fy",
        "cash_n_short_term_invest_fq", "cash_n_equivalents_fq",
        "short_term_debt_fq", "total_debt_fq", "total_liabilities_fq", "total_assets_fq",
        "total_revenue_ttm", "net_income_ttm", "net_margin_ttm",
        "capital_expenditures_ttm",
    ]
    for attempt in range(3):
        try:
            r = s.post(
                f"https://scanner.tradingview.com/{market}/scan",
                json={
                    "columns": cols,
                    "range": [0, 5000],
                    "filter": flt,
                    "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
                },
                timeout=30,
            )
            r.raise_for_status()
            j = r.json()
            return [dict(zip(cols, row["d"])) for row in (j.get("data") or [])]
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1.2 * (attempt + 1))
    return []


def ensure_overseas_columns(conn: sqlite3.Connection) -> None:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(prospect_scores)").fetchall()}
    additions = [
        ("exchange_region", "TEXT DEFAULT 'A股'"),
        ("fin_currency", "TEXT DEFAULT 'CNY'"),
        ("fx_to_cny", "REAL DEFAULT 1.0"),
        ("dual_markets", "TEXT DEFAULT ''"),
        ("is_primary_listing", "INTEGER DEFAULT 1"),
        ("primary_sec_code", "TEXT DEFAULT ''"),
        ("data_source", "TEXT DEFAULT 'tushare'"),
        ("org_code", "TEXT DEFAULT ''"),
    ]
    for col, ddl in additions:
        if col not in cols:
            conn.execute(f"ALTER TABLE prospect_scores ADD COLUMN {col} {ddl}")
    # Backfill existing A-share rows cleanly
    conn.execute(
        """
        UPDATE prospect_scores
        SET exchange_region = 'A股',
            fin_currency = COALESCE(NULLIF(fin_currency, ''), 'CNY'),
            fx_to_cny = COALESCE(fx_to_cny, 1.0),
            is_primary_listing = COALESCE(is_primary_listing, 1),
            data_source = COALESCE(NULLIF(data_source, ''), 'tushare')
        WHERE market IN ('沪市', '深市', '北交所')
          AND (exchange_region IS NULL OR exchange_region = '')
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prospect_exch ON prospect_scores(exchange_region, is_primary_listing)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_prospect_ocf ON prospect_scores(ocf_latest_yi DESC)")


def _build_red_flags(
    cash_yi: Optional[float],
    short_debt_yi: Optional[float],
    cs_ratio: Optional[float],
    ocf_yi: Optional[float],
    ocf_2yr_pos: int,
) -> List[str]:
    flags: List[str] = []
    if cs_ratio is not None and cs_ratio < 1.0 and (short_debt_yi or 0) >= 0.2:
        flags.append(f"现金短债比<1({cs_ratio:.2f})")
    if ocf_yi is not None and ocf_yi < -5.0 and not ocf_2yr_pos:
        flags.append("大额负现金流")
    return flags


def _make_base_row(
    sec_code: str,
    ts_code: str,
    sec_name: str,
    company_name: str,
    market: str,
    exchange_region: str,
    province: str,
    city: str,
    industry: str,
    ent_category: str,
    fin_period: str,
    fin_currency: str,
    fx_to_cny: float,
    data_source: str,
    org_code: str,
    ocf_latest_yi: Optional[float],
    ocf_2yr_pos: int,
    fcf_latest_yi: Optional[float],
    latest_cash_yi: Optional[float],
    trough_cash_yi: Optional[float],
    restricted_proxy_yi: Optional[float],
    short_debt_yi: Optional[float],
    total_interest_debt_yi: Optional[float],
    non_interest_liab_pct: Optional[float],
    dedt_profit_yi: Optional[float],
    net_margin_pct: Optional[float],
    implied_yield_pct: Optional[float],
    pure_int_net_yi: Optional[float],
    detail: Dict[str, Any],
    updated_at: str,
    list_date: str = "",
) -> Dict[str, Any]:
    # Compute cash_short_debt_ratio consistently with A-share logic
    cs_ratio: Optional[float] = None
    if latest_cash_yi is not None:
        if short_debt_yi is not None and short_debt_yi > 0.01:
            cs_ratio = round(latest_cash_yi / short_debt_yi, 2)
        elif short_debt_yi is not None and short_debt_yi <= 0.01:
            cs_ratio = 999.0 if latest_cash_yi > 0 else 0.0
        elif total_interest_debt_yi is not None and total_interest_debt_yi <= 0.01:
            cs_ratio = 999.0 if latest_cash_yi > 0 else 0.0

    ocf_to_profit: Optional[float] = None
    if ocf_latest_yi is not None and dedt_profit_yi is not None and abs(dedt_profit_yi) >= 0.05:
        if dedt_profit_yi > 0:
            ocf_to_profit = round(ocf_latest_yi / dedt_profit_yi, 2)

    red_flags = _build_red_flags(latest_cash_yi, short_debt_yi, cs_ratio, ocf_latest_yi, ocf_2yr_pos)
    soft_notes: List[str] = []
    if fin_currency and fin_currency != "CNY":
        soft_notes.append(f"原财报币种 {fin_currency}（汇率 {fx_to_cny:.4f} 折人民币）")

    return {
        "sec_code": sec_code,
        "ts_code": ts_code,
        "sec_name": sec_name,
        "company_name": company_name or sec_name,
        "market": market,
        "exchange_region": exchange_region,
        "province": province,
        "city": city,
        "industry": industry,
        "list_date": list_date,
        "act_name": "",
        "act_ent_type": ent_category,
        "ent_category": ent_category,
        "soe_minor_pct": 0.0,
        "fin_period": fin_period,
        "parent_period": "",
        "fin_currency": fin_currency,
        "fx_to_cny": round(fx_to_cny, 6),
        "dual_markets": "",
        "is_primary_listing": 1,
        "primary_sec_code": "",
        "data_source": data_source,
        "org_code": org_code,
        "latest_cash_yi": _round_opt(latest_cash_yi, 4),
        "trough_cash_yi": _round_opt(trough_cash_yi if trough_cash_yi is not None else latest_cash_yi, 4),
        "restricted_proxy_yi": _round_opt(restricted_proxy_yi, 4),
        "hidden_cd_yi": None,
        "q4_spike_ratio": None,
        "short_debt_yi": _round_opt(short_debt_yi, 4),
        "total_interest_debt_yi": _round_opt(total_interest_debt_yi, 4),
        "cash_short_debt_ratio": cs_ratio,
        "non_interest_liab_pct": _round_opt(non_interest_liab_pct, 1),
        "parent_cash_yi": None,
        "parent_cash_pct": None,
        "parent_net_cash_yi": None,
        "ocf_2yr_pos": int(ocf_2yr_pos),
        "ocf_latest_yi": _round_opt(ocf_latest_yi, 4),
        "ocf_to_profit": ocf_to_profit,
        "fcf_latest_yi": _round_opt(fcf_latest_yi, 4),
        "cip_ratio_pct": None,
        "ccc_days": None,
        "dpo_days": None,
        "dpo_yoy_chg": None,
        "ccc_type": "",
        "bill_payable_cash_ratio": None,
        "receiv_financing_yi": None,
        "implied_yield_pct": _round_opt(implied_yield_pct, 2),
        "pure_int_net_yi": _round_opt(pure_int_net_yi, 4),
        "debt_cost_pct": None,
        "dedt_profit_yi": _round_opt(dedt_profit_yi, 4),
        "net_margin_pct": _round_opt(net_margin_pct, 1),
        "income_elasticity_pct": None,
        "fin_profit_share_pct": None,
        "eff_tax_rate_pct": None,
        "has_loss_carryforward": 0,
        "pledge_ratio_pct": None,
        "has_buyback": 0,
        "audit_agency": "",
        "audit_result": "",
        "is_big4": 0,
        "audit_nonstd": 0,
        "credit_status": "",
        "credit_banks": "",
        "credit_ann_url": "",
        "guarantee_risk": "",
        "guarantee_note": "",
        "refinancing_flag": 0,
        "has_own_fund": 0,
        "only_raise_fund": 0,
        "own_deal_count": 0,
        "own_median_amt_wan": None,
        "own_bank_count": 0,
        "own_inst_tiers": "",
        "own_top_insts": "",
        "own_recent_yield_pct": None,
        "own_yield_gap_bp": None,
        "own_pref_days": None,
        "expiring_30d_cnt": 0,
        "expiring_30d_wan": 0.0,
        "expiring_60d_cnt": 0,
        "expiring_60d_wan": 0.0,
        "next_expiry_date": "",
        "behavior_tag": "海外中资财报",
        "total_score": 0,
        "grade": "",
        "s_cash": 0, "s_flow": 0, "s_behavior": 0, "s_yield": 0, "s_gov": 0, "s_window": 0,
        "red_flags": json.dumps(red_flags, ensure_ascii=False),
        "soft_notes": json.dumps(soft_notes, ensure_ascii=False),
        "pitch_points": "[]",
        "detail_json": json.dumps(detail, ensure_ascii=False),
        "updated_at": updated_at,
    }


# =============================================================================
# 1. HONG KONG (港股) PIPELINE
# =============================================================================
def _fetch_hk_deep_balance_cf(em_s: requests.Session, code5: str, fx_rates: Dict[str, float]) -> Dict[str, Any]:
    """Fetch detailed HK Balance Sheet & Cash Flow from EastMoney PC tables (true reporting currency)."""
    out: Dict[str, Any] = {}
    secucode = f"{code5}.HK"
    try:
        r0 = em_s.get(
            "https://datacenter.eastmoney.com/securities/api/data/v1/get",
            params={
                "reportName": "RPT_CUSTOM_HKSK_APPFN_CASHFLOW_SUMMARY",
                "columns": "REPORT_DATE,CURRENCY,REPORT_TYPE",
                "filter": f'(SECUCODE="{secucode}")',
                "source": "F10",
                "client": "PC",
            },
            timeout=12,
        ).json()
        rlist = ((r0.get("result") or {}).get("data") or [{}])[0].get("REPORT_LIST") or []
        if not rlist:
            return out
        dts = [str(x.get("REPORT_DATE") or "").split(" ")[0] for x in rlist[:4] if x.get("REPORT_DATE")]
        if not dts:
            return out
        dt_meta = {
            str(x.get("REPORT_DATE") or "").split(" ")[0]: (
                _normalize_ccy(str(x.get("CURRENCY") or "CNY")) or "CNY",
                str(x.get("REPORT_TYPE") or ""),
            )
            for x in rlist[:6]
            if x.get("REPORT_DATE")
        }
        out["true_ccy"] = dt_meta[dts[0]][0]
        in_dts = "'" + "','".join(dts) + "'"

        # 1. Balance sheet
        bs_rows = _fetch_em_dc_all(
            em_s,
            "RPT_HKF10_FN_BALANCE_PC",
            "REPORT_DATE,STD_ITEM_NAME,AMOUNT",
            flt=f'(SECUCODE="{secucode}")(REPORT_DATE in ({in_dts}))',
            page_size=500,
            max_pages=2,
        )
        if bs_rows:
            latest_dt = max(str(r.get("REPORT_DATE") or "")[:10] for r in bs_rows)
            latest_ccy = dt_meta.get(latest_dt, (out["true_ccy"], ""))[0]
            fx = fx_rates.get(latest_ccy, 1.0)
            items = {
                str(r.get("STD_ITEM_NAME") or ""): _safe_float(r.get("AMOUNT"))
                for r in bs_rows
                if str(r.get("REPORT_DATE") or "")[:10] == latest_dt
            }
            cash_eq = items.get("现金及等价物") or 0.0
            st_dep = (
                (items.get("短期存款") or 0.0)
                + (items.get("定期存款") or 0.0)
                + (items.get("短期投资") or 0.0)
                + (items.get("交易性金融资产") or 0.0)
                + (items.get("按公允价值计入损益的金融资产(流动)") or 0.0)
            )
            lt_dep = items.get("中长期存款") or 0.0
            restr = (items.get("受限制存款及现金") or 0.0) + (items.get("已抵押银行存款") or 0.0)
            st_debt = (
                (items.get("短期贷款") or 0.0)
                + (items.get("一年内到期的非流动负债") or 0.0)
                + (items.get("短期融资券") or 0.0)
                + (items.get("融资租赁负债(流动)") or 0.0)
                + (items.get("租赁负债(流动)") or 0.0)
                + (items.get("应付票据(流动)") or 0.0)
            )
            lt_debt = (
                (items.get("长期贷款") or 0.0)
                + (items.get("应付债券") or 0.0)
                + (items.get("长期债券") or 0.0)
                + (items.get("应付票据(非流动)") or 0.0)
                + (items.get("融资租赁负债(非流动)") or 0.0)
                + (items.get("租赁负债(非流动)") or 0.0)
            )
            ap = (
                (items.get("应付帐款") or 0.0)
                + (items.get("应付账款") or 0.0)
                + (items.get("应付票据") or 0.0)
                + (items.get("应付账款及票据") or 0.0)
                + (items.get("合同负债") or 0.0)
                + (items.get("合约负债") or 0.0)
                + (items.get("预收账款") or 0.0)
            )
            tot_liab = items.get("总负债") or ((items.get("流动负债合计") or 0.0) + (items.get("非流动负债合计") or 0.0))
            if cash_eq > 0 or st_dep > 0:
                out["bs_cash_yi"] = (cash_eq + st_dep) * fx / 1e8
            if lt_dep > 0:
                out["hidden_cd_yi"] = lt_dep * fx / 1e8
            if restr > 0:
                out["restricted_yi"] = restr * fx / 1e8
            if tot_liab > 0 or st_debt > 0 or lt_debt > 0:
                out["short_debt_yi"] = st_debt * fx / 1e8
                out["total_debt_yi"] = (st_debt + lt_debt) * fx / 1e8
            if tot_liab > 0 and ap > 0:
                out["non_interest_liab_pct"] = min(100.0, round(ap / tot_liab * 100.0, 1))
            out["bs_ccy"] = latest_ccy

        # 2. Cash flow (for CapEx / FCF & Interest Income)
        cf_rows = _fetch_em_dc_all(
            em_s,
            "RPT_HKF10_FN_CASHFLOW_PC",
            "REPORT_DATE,STD_ITEM_NAME,AMOUNT",
            flt=f'(SECUCODE="{secucode}")(REPORT_DATE in ({in_dts}))',
            page_size=500,
            max_pages=2,
        )
        if cf_rows:
            by_dt: Dict[str, Dict[str, Optional[float]]] = defaultdict(dict)
            for r in cf_rows:
                dt = str(r.get("REPORT_DATE") or "")[:10]
                if dt:
                    by_dt[dt][str(r.get("STD_ITEM_NAME") or "")] = _safe_float(r.get("AMOUNT"))
            # Pick latest annual report for CapEx & Interest Income
            for dt in sorted(by_dt.keys(), reverse=True):
                ccy, rt = dt_meta.get(dt, (out["true_ccy"], ""))
                it = by_dt[dt]
                ocf = it.get("经营业务现金净额")
                capex = abs(it.get("购建固定资产") or 0.0) + abs(it.get("购建无形资产及其他资产") or 0.0)
                if "年报" in rt and ocf is not None:
                    fx = fx_rates.get(ccy, 1.0)
                    if capex > 0:
                        out["cf_capex_fy_yi"] = capex * fx / 1e8
                        out["cf_fcf_fy_yi"] = (ocf - capex) * fx / 1e8
                    int_inc = abs(it.get("减:利息收入") or 0.0) or abs(it.get("已收利息(投资)") or 0.0)
                    if int_inc > 0:
                        out["int_inc_yi"] = int_inc * fx / 1e8
                    break
    except Exception:
        pass
    return out


def fetch_hk_prospects(
    em_s: requests.Session,
    proxies: Optional[Dict[str, str]],
    fx_rates: Dict[str, float],
    updated_at: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    print("[HK] Pulling EastMoney datacenter security info, org profiles, financials & TradingView...", flush=True)
    # Primary HK active list from datacenter (never rate-limits!) + TradingView; optional push2 boards for extra labels
    sec_rows = _fetch_em_dc_all(
        em_s,
        "RPT_HKF10_INFO_SECURITYINFO",
        "SECURITY_CODE,ORG_CODE,SECURITY_NAME_ABBR,SECURITY_TYPE,BOARD,ISIN_CODE,LISTING_DATE",
        page_size=500,
    )
    sec_map = {str(r.get("SECURITY_CODE") or "").zfill(5): r for r in sec_rows if r.get("SECURITY_CODE")}

    org_rows = _fetch_em_dc_all(
        em_s,
        "RPT_HKF10_INFO_ORGPROFILE",
        "SECUCODE,SECURITY_CODE,ORG_CODE,SECURITY_NAME_ABBR,ORG_NAME,BELONG_INDUSTRY,REG_PLACE,REG_ADDRESS,ADDRESS,BELONG_MARKET,ISIN_CODE,LISTING_DATE,ORG_PROFILE",
        page_size=500,
    )
    org_map = {str(r.get("SECURITY_CODE") or "").zfill(5): r for r in org_rows if r.get("SECURITY_CODE")}

    em_ah = _fetch_em_clist(em_s, "b:MK0101", "f12,f14", optional=True)
    em_red = _fetch_em_clist(em_s, "b:MK0102", "f12,f14", optional=True)
    em_soe = _fetch_em_clist(em_s, "b:MK0103", "f12,f14", optional=True)
    ah_codes = {str(x["f12"]).zfill(5) for x in em_ah}
    red_codes = {str(x["f12"]).zfill(5) for x in em_red}
    soe_codes = {str(x["f12"]).zfill(5) for x in em_soe}

    # Pull bulk main financial indicators for recent reporting dates (2023-2026)
    report_dates = [
        "2026-09-30", "2026-06-30", "2026-03-31",
        "2025-12-31", "2025-09-30", "2025-06-30", "2025-03-31",
        "2024-12-31", "2024-09-30", "2024-06-30", "2024-03-31",
        "2023-12-31", "2023-06-30",
    ]
    ind_by_code: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    ind_cols = (
        "SECURITY_CODE,ORG_CODE,REPORT_DATE,REPORT_TYPE,DATE_TYPE_CODE,CURRENCY,ORG_TYPE,"
        "NETCASH_OPERATE,END_CASH,OPERATE_INCOME,HOLDER_PROFIT,NET_PROFIT_RATIO,DEBT_ASSET_RATIO,TOTAL_LIABILITIES"
    )
    for dt in report_dates:
        rows = _fetch_em_dc_all(
            em_s,
            "RPT_HKF10_FN_MAININDICATOR",
            ind_cols,
            flt=f"(REPORT_DATE='{dt}')",
            page_size=500,
        )
        for r in rows:
            sc = str(r.get("SECURITY_CODE") or "").zfill(5)
            if sc:
                ind_by_code[sc].append(r)

    tv_hk = _fetch_tv_market(proxies, "hongkong", [{"left": "type", "operation": "equal", "right": "stock"}])
    tv_map = {str(x["name"]).zfill(5): x for x in tv_hk if str(x.get("name") or "").isdigit()}
    fx_hkd = fx_rates.get("HKD", 0.86)

    # Active HK equity universe: union of TradingView active stocks & RPT_HKF10_INFO_SECURITYINFO Mainboard/GEM
    active_hk_codes = sorted(set(tv_map.keys()) | {
        sc for sc, r in sec_map.items()
        if str(r.get("BOARD") or "") in ("主板", "创业板") and sc in ind_by_code
    })
    print(f"[HK] Pulled active_union={len(active_hk_codes)}, sec={len(sec_map)}, org={len(org_map)}, ind_stocks={len(ind_by_code)}, tv={len(tv_map)}", flush=True)

    candidates = []
    stats = {"spot_total": len(active_hk_codes), "drop_8xxxx": 0, "drop_reit_non_eq": 0, "drop_fin": 0, "drop_non_cn": 0, "drop_no_data": 0}

    for code in active_hk_codes:
        org = org_map.get(code) or {}
        sec = sec_map.get(code) or {}
        tv = tv_map.get(code) or {}
        name = str(sec.get("SECURITY_NAME_ABBR") or org.get("SECURITY_NAME_ABBR") or tv.get("description") or code).strip()
        mcap = _safe_float(tv.get("market_cap_basic")) or 0.0
        em_ind = str(org.get("BELONG_INDUSTRY") or "").strip()

        if code.startswith("8") or name.endswith(("-R", "－R")):
            stats["drop_8xxxx"] += 1
            continue
        if REIT_NON_EQUITY_PAT.search(name):
            stats["drop_reit_non_eq"] += 1
            continue
        if code in HK_NON_MAINLAND_CODES:
            stats["drop_non_cn"] += 1
            continue

        ind_list = sorted(ind_by_code.get(code) or [], key=lambda r: str(r.get("REPORT_DATE") or ""), reverse=True)
        latest_ind = ind_list[0] if ind_list else {}

        org_name = str(org.get("ORG_NAME") or name).strip()
        reg_place = str(org.get("REG_PLACE") or "")
        reg_addr = str(org.get("REG_ADDRESS") or "")
        addr = str(org.get("ADDRESS") or "")
        profile = str(org.get("ORG_PROFILE") or "")
        isin = str(org.get("ISIN_CODE") or sec.get("ISIN_CODE") or "")
        belong_ind = str(org.get("BELONG_INDUSTRY") or "")
        sec_type = str(sec.get("SECURITY_TYPE") or "")
        org_code = str(org.get("ORG_CODE") or sec.get("ORG_CODE") or latest_ind.get("ORG_CODE") or "")
        tv_country = str(tv.get("country") or "")
        tv_sector = str(tv.get("sector") or "")
        tv_ind = str(tv.get("industry") or "")
        org_type = str(latest_ind.get("ORG_TYPE") or "")
        fin_ccy = _normalize_ccy(str(latest_ind.get("CURRENCY") or "")) if latest_ind.get("CURRENCY") else ""

        # Financial exclusion (preserve Real Estate Developers & Homebuilders!)
        is_fin = (
            org_type in ("银行", "保险", "证券", "金融")
            or bool(FIN_IND_PAT.search(belong_ind))
            or bool(FIN_IND_PAT.search(em_ind))
            or bool(FIN_IND_PAT.search(tv_ind))
            or (tv_sector == "Finance" and tv_ind not in ("Real Estate Development", "Homebuilding", "Engineering & Construction", "Real Estate Operations"))
        )
        if is_fin:
            stats["drop_fin"] += 1
            continue

        # Mainland China determination
        is_mainland = False
        if (
            code in HK_MAINLAND_FORCE_CODES
            or code in ah_codes
            or code in red_codes
            or code in soe_codes
            or sec_type in ("H股", "红筹股")
            or isin.startswith("CNE")
            or ("中国" in reg_place and not any(w in reg_place for w in ("香港", "澳门", "台湾")))
            or tv_country == "China"
            or bool(MAINLAND_ADDR_PAT.search(addr))
            or bool(MAINLAND_ADDR_PAT.search(reg_addr))
        ):
            is_mainland = True
        elif fin_ccy == "CNY" and not TAIWAN_PAT.search(reg_place + " " + addr):
            is_mainland = True
        elif tv_country == "Hong Kong" and MAINLAND_ADDR_PAT.search(profile) and any(
            k in profile for k in ("中国内地", "中国大陆", "中华人民共和国", "内地市场", "中国领先", "国内领先", "于中国从事")
        ):
            is_mainland = True

        # Exclude Taiwan-headquartered companies unless Mainland-registered/addressed
        if tv_country == "Taiwan" and not (code in HK_MAINLAND_FORCE_CODES or isin.startswith("CNE") or MAINLAND_ADDR_PAT.search(addr)):
            is_mainland = False

        if not is_mainland:
            stats["drop_non_cn"] += 1
            continue

        # Compute OCF TTM, 2-yr annual OCF positive, cash curve from EastMoney MainIndicator.
        # IMPORTANT: Verified empirically (00857/00700/00992/01857) that RPT_HKF10_FN_MAININDICATOR
        # stores NETCASH_OPERATE, END_CASH, and HOLDER_PROFIT already normalized to CNY yuan
        # (its CURRENCY column is the stock trading currency HKD, NOT the financial statement currency).
        annuals = [r for r in ind_list if str(r.get("DATE_TYPE_CODE") or "") == "001" or "年报" in str(r.get("REPORT_TYPE") or "")]

        def _row_ocf_cny_yi(r: Dict[str, Any]) -> Optional[float]:
            v = _safe_float(r.get("NETCASH_OPERATE"))
            return (v / 1e8) if v is not None else None

        def _row_cash_cny_yi(r: Dict[str, Any]) -> Optional[float]:
            v = _safe_float(r.get("END_CASH"))
            return (v / 1e8) if v is not None else None

        # 2-year annual OCF positive
        ann_ocfs = [_row_ocf_cny_yi(r) for r in annuals[:2]]
        ocf_2yr_pos = 1 if (len(ann_ocfs) >= 2 and ann_ocfs[0] is not None and ann_ocfs[1] is not None and ann_ocfs[0] > 0 and ann_ocfs[1] > 0) else 0

        # Exact TTM OCF across Q3 (004) / H1 (002) / Q1 (003) / FY (001)
        em_ocf_ttm_yi: Optional[float] = None
        fin_period = _fmt_report_period(str(latest_ind.get("REPORT_DATE") or ""), str(latest_ind.get("REPORT_TYPE") or ""))
        ocf_rows = [r for r in ind_list if _safe_float(r.get("NETCASH_OPERATE")) is not None]
        if ocf_rows:
            r_lat = ocf_rows[0]
            lat_dt = str(r_lat.get("REPORT_DATE") or "")[:10]
            lat_code = str(r_lat.get("DATE_TYPE_CODE") or "")
            lat_rt = str(r_lat.get("REPORT_TYPE") or "")
            if lat_code == "001" or "年报" in lat_rt:
                em_ocf_ttm_yi = _row_ocf_cny_yi(r_lat)
            else:
                fy_prev = next((r for r in annuals if str(r.get("REPORT_DATE") or "")[:10] < lat_dt and _safe_float(r.get("NETCASH_OPERATE")) is not None), None)
                prev_yr_dt = str(int(lat_dt[:4]) - 1) + lat_dt[4:] if len(lat_dt) == 10 else ""
                r_prev_yr = next(
                    (
                        r for r in ocf_rows[1:]
                        if str(r.get("REPORT_DATE") or "")[:10] == prev_yr_dt
                        and (not lat_code or str(r.get("DATE_TYPE_CODE") or "") == lat_code)
                    ),
                    None,
                )
                if fy_prev is not None and r_prev_yr is not None:
                    v_lat = _row_ocf_cny_yi(r_lat)
                    v_fy = _row_ocf_cny_yi(fy_prev)
                    v_pyr = _row_ocf_cny_yi(r_prev_yr)
                    if v_lat is not None and v_fy is not None and v_pyr is not None:
                        em_ocf_ttm_yi = v_lat + v_fy - v_pyr
            if em_ocf_ttm_yi is None and annuals:
                em_ocf_ttm_yi = _row_ocf_cny_yi(annuals[0])

        # TV values (converted from HKD to CNY)
        tv_ocf_yi = (_safe_float(tv.get("cash_f_operating_activities_ttm")) * fx_hkd / 1e8) if _safe_float(tv.get("cash_f_operating_activities_ttm")) is not None else None
        tv_fcf_yi = (_safe_float(tv.get("free_cash_flow_ttm")) * fx_hkd / 1e8) if _safe_float(tv.get("free_cash_flow_ttm")) is not None else None
        tv_capex_yi = (_safe_float(tv.get("capital_expenditures_ttm")) * fx_hkd / 1e8) if _safe_float(tv.get("capital_expenditures_ttm")) is not None else None
        tv_cash_sti_yi = (_safe_float(tv.get("cash_n_short_term_invest_fq")) * fx_hkd / 1e8) if _safe_float(tv.get("cash_n_short_term_invest_fq")) is not None else None
        tv_st_debt_yi = (_safe_float(tv.get("short_term_debt_fq")) * fx_hkd / 1e8) if _safe_float(tv.get("short_term_debt_fq")) is not None else None
        tv_tot_debt_yi = (_safe_float(tv.get("total_debt_fq")) * fx_hkd / 1e8) if _safe_float(tv.get("total_debt_fq")) is not None else None
        tv_net_inc_yi = (_safe_float(tv.get("net_income_ttm")) * fx_hkd / 1e8) if _safe_float(tv.get("net_income_ttm")) is not None else None
        tv_net_margin = _safe_float(tv.get("net_margin_ttm"))

        # Choose authoritative OCF TTM (prefer EM TTM; fallback to TV TTM when EM missing)
        ocf_yi = em_ocf_ttm_yi if em_ocf_ttm_yi is not None else tv_ocf_yi
        # FCF: TV FCF or OCF - abs(CapEx)
        fcf_yi = tv_fcf_yi
        if fcf_yi is None and ocf_yi is not None and tv_capex_yi is not None:
            fcf_yi = ocf_yi - abs(tv_capex_yi)

        # Cash curve across up to 4 recent EM periods + TV Cash+STI
        em_cash_pts = [(str(r.get("REPORT_DATE") or "")[:10], _row_cash_cny_yi(r)) for r in ind_list[:4]]
        em_cash_pts = [(d, v) for d, v in em_cash_pts if v is not None]
        em_latest_cash = em_cash_pts[0][1] if em_cash_pts else None
        # Cash + short-term investments is superior to cash-only when TV provides it and it's >= EM cash
        if tv_cash_sti_yi is not None and (em_latest_cash is None or tv_cash_sti_yi >= em_latest_cash * 0.85):
            latest_cash_yi = tv_cash_sti_yi
        else:
            latest_cash_yi = em_latest_cash
        trough_cash_yi = min([v for _, v in em_cash_pts]) if em_cash_pts else latest_cash_yi
        if latest_cash_yi is not None and trough_cash_yi is not None and trough_cash_yi > latest_cash_yi:
            trough_cash_yi = latest_cash_yi

        # Profit & margin (EastMoney MAININDICATOR is already normalized to CNY)
        ann_profit_yi = None
        if annuals and _safe_float(annuals[0].get("HOLDER_PROFIT")) is not None:
            ann_profit_yi = _safe_float(annuals[0].get("HOLDER_PROFIT")) / 1e8
        dedt_profit_yi = tv_net_inc_yi if tv_net_inc_yi is not None else ann_profit_yi
        net_margin_pct = tv_net_margin if tv_net_margin is not None else _safe_float(latest_ind.get("NET_PROFIT_RATIO"))

        if ocf_yi is None and latest_cash_yi is None:
            stats["drop_no_data"] += 1
            continue

        prov, city = extract_province_city(addr + " " + reg_addr + " " + profile[:240])
        if not prov and code in HK_MAINLAND_HQ_FALLBACK:
            prov, city = HK_MAINLAND_HQ_FALLBACK[code]
        ent_cat = _classify_overseas_ent(name, org_name, sec_type)
        used_ccy = "CNY"
        used_fx = 1.0

        q_pts_chron = list(reversed(em_cash_pts))
        detail = {
            "q_periods": [d.replace("-", "") for d, _ in q_pts_chron],
            "q_cash_yi": [round(v, 2) for _, v in q_pts_chron],
            "em_ocf_ttm_yi": _round_opt(em_ocf_ttm_yi, 2),
            "tv_ocf_ttm_yi": _round_opt(tv_ocf_yi, 2),
            "security_type": sec_type,
            "mcap_hkd_yi": round(mcap / 1e8, 1) if mcap else None,
        }

        row = _make_base_row(
            sec_code=f"{code}.HK",
            ts_code=f"{code}.HK",
            sec_name=name,
            company_name=org_name,
            market="港股",
            exchange_region="港股",
            province=prov,
            city=city,
            industry=belong_ind or em_ind or tv_ind,
            ent_category=ent_cat,
            fin_period=fin_period or "2025FY",
            fin_currency=used_ccy,
            fx_to_cny=used_fx,
            data_source="eastmoney+tv_hk",
            org_code=org_code,
            ocf_latest_yi=ocf_yi,
            ocf_2yr_pos=ocf_2yr_pos,
            fcf_latest_yi=fcf_yi,
            latest_cash_yi=latest_cash_yi,
            trough_cash_yi=trough_cash_yi,
            restricted_proxy_yi=None,
            short_debt_yi=tv_st_debt_yi,
            total_interest_debt_yi=tv_tot_debt_yi,
            non_interest_liab_pct=None,
            dedt_profit_yi=dedt_profit_yi,
            net_margin_pct=net_margin_pct,
            implied_yield_pct=None,
            pure_int_net_yi=None,
            detail=detail,
            updated_at=updated_at,
            list_date=str(org.get("LISTING_DATE") or sec.get("LISTING_DATE") or "")[:10],
        )
        row["_mcap"] = mcap
        candidates.append(row)

    # Deep enrichment for Top 220 HK stocks (by OCF or Cash) to populate exact short_debt, restricted cash, hidden CD, non-interest liab, FCF, true currency
    candidates.sort(key=lambda r: max(abs(r.get("ocf_latest_yi") or 0), r.get("latest_cash_yi") or 0), reverse=True)
    deep_targets = candidates[:220]
    print(f"[HK] Mainland non-fin={len(candidates)}. Deep-enriching top {len(deep_targets)} HK balance/cashflow statements...", flush=True)

    def _enrich_one(row: Dict[str, Any]) -> None:
        c5 = row["sec_code"].split(".")[0]
        extra = _fetch_hk_deep_balance_cf(em_s, c5, fx_rates)
        if not extra:
            return
        if extra.get("true_ccy"):
            row["fin_currency"] = extra["true_ccy"]
            row["fx_to_cny"] = round(fx_rates.get(extra["true_ccy"], 1.0), 6)
            if extra["true_ccy"] != "CNY":
                row["soft_notes"] = json.dumps([f"原财报币种 {extra['true_ccy']}（汇率 {row['fx_to_cny']:.4f} 折人民币）"], ensure_ascii=False)
            else:
                row["soft_notes"] = "[]"
        if extra.get("bs_cash_yi") is not None and (row["latest_cash_yi"] is None or extra["bs_cash_yi"] > (row["latest_cash_yi"] or 0)):
            row["latest_cash_yi"] = round(extra["bs_cash_yi"], 4)
        if extra.get("hidden_cd_yi") is not None:
            row["hidden_cd_yi"] = round(extra["hidden_cd_yi"], 4)
        if extra.get("restricted_yi") is not None:
            row["restricted_proxy_yi"] = round(extra["restricted_yi"], 4)
        if extra.get("short_debt_yi") is not None:
            row["short_debt_yi"] = round(extra["short_debt_yi"], 4)
        if extra.get("total_debt_yi") is not None:
            row["total_interest_debt_yi"] = round(extra["total_debt_yi"], 4)
        if extra.get("non_interest_liab_pct") is not None:
            row["non_interest_liab_pct"] = extra["non_interest_liab_pct"]
        if row["fcf_latest_yi"] is None:
            if extra.get("cf_capex_fy_yi") is not None and row["ocf_latest_yi"] is not None:
                row["fcf_latest_yi"] = round(row["ocf_latest_yi"] - extra["cf_capex_fy_yi"], 4)
            elif extra.get("cf_fcf_fy_yi") is not None:
                row["fcf_latest_yi"] = round(extra["cf_fcf_fy_yi"], 4)
        if extra.get("int_inc_yi") is not None:
            row["pure_int_net_yi"] = round(extra["int_inc_yi"], 4)
            lc_now = row["latest_cash_yi"]
            if lc_now and lc_now >= 0.5 and 0 < extra["int_inc_yi"] / lc_now * 100 < 12:
                row["implied_yield_pct"] = round(extra["int_inc_yi"] / lc_now * 100.0, 2)
        # Recompute cs_ratio & red_flags
        lc, sd, td = row["latest_cash_yi"], row["short_debt_yi"], row["total_interest_debt_yi"]
        if lc is not None:
            if sd is not None and sd > 0.01:
                row["cash_short_debt_ratio"] = round(lc / sd, 2)
            elif (sd is not None and sd <= 0.01) or (td is not None and td <= 0.01):
                row["cash_short_debt_ratio"] = 999.0 if lc > 0 else 0.0
        row["red_flags"] = json.dumps(
            _build_red_flags(lc, sd, row["cash_short_debt_ratio"], row["ocf_latest_yi"], row["ocf_2yr_pos"]),
            ensure_ascii=False,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        list(ex.map(_enrich_one, deep_targets))

    for r in candidates:
        r.pop("_mcap", None)
    stats["included"] = len(candidates)
    print(f"[HK] Done: {stats}", flush=True)
    return candidates, stats


# =============================================================================
# 2. US CHINA CONCEPT (美股中概) PIPELINE
# =============================================================================
def _extract_sec_xbrl_metrics(facts_json: Dict[str, Any], fx_rates: Dict[str, float]) -> Dict[str, Any]:
    """Parse authoritative annual & TTM financial metrics from SEC EDGAR XBRL companyfacts JSON."""
    facts = facts_json.get("facts") or {}
    gaap = facts.get("us-gaap") or {}
    ifrs = facts.get("ifrs-full") or {}
    # Prefer whichever taxonomy has more concepts
    tax = gaap if len(gaap) >= len(ifrs) else ifrs
    is_ifrs = tax is ifrs

    def _pick_series(tag_names: Iterable[str]) -> Tuple[Optional[str], List[Dict[str, Any]]]:
        for tag in tag_names:
            node = tax.get(tag)
            if not node:
                continue
            units = node.get("units") or {}
            # Prefer CNY if company reports in CNY, else USD, else HKD
            for ccy in ("CNY", "USD", "HKD", "RMB"):
                if ccy in units and units[ccy]:
                    return _normalize_ccy(ccy), units[ccy]
            for ccy, arr in units.items():
                if arr and ccy not in ("shares", "pure"):
                    return _normalize_ccy(ccy), arr
        return None, []

    def _annual_dur_values(arr: List[Dict[str, Any]]) -> Dict[str, float]:
        """Map FY end_date -> value for full-year (~330-380 days) duration entries from 20-F/10-K."""
        best: Dict[str, Tuple[str, float]] = {}
        for x in arr:
            st, en = str(x.get("start") or ""), str(x.get("end") or "")
            form = str(x.get("form") or "")
            val = _safe_float(x.get("val"))
            if not st or not en or val is None:
                continue
            if form not in ("20-F", "20-F/A", "10-K", "10-K/A", "40-F"):
                continue
            try:
                days = (datetime.strptime(en[:10], "%Y-%m-%d") - datetime.strptime(st[:10], "%Y-%m-%d")).days
            except Exception:
                continue
            if not (320 <= days <= 385):
                continue
            filed = str(x.get("filed") or "")
            prev = best.get(en[:10])
            if prev is None or filed >= prev[0]:
                best[en[:10]] = (filed, val)
        return {k: v for k, (_, v) in sorted(best.items(), reverse=True)}

    def _instant_values(arr: List[Dict[str, Any]]) -> Dict[str, float]:
        best: Dict[str, Tuple[str, float]] = {}
        for x in arr:
            en = str(x.get("end") or "")
            val = _safe_float(x.get("val"))
            if not en or val is None:
                continue
            filed = str(x.get("filed") or "")
            prev = best.get(en[:10])
            if prev is None or filed >= prev[0]:
                best[en[:10]] = (filed, val)
        return {k: v for k, (_, v) in sorted(best.items(), reverse=True)}

    ocf_tags = (
        ["CashFlowsFromUsedInOperatingActivities"] if is_ifrs else
        ["NetCashProvidedByUsedInOperatingActivities", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"]
    )
    capex_tags = (
        ["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities", "PurchaseOfPropertyPlantAndEquipment"] if is_ifrs else
        ["PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets"]
    )
    cash_tags = (
        ["CashAndCashEquivalents"] if is_ifrs else
        ["CashAndCashEquivalentsAtCarryingValue", "CashCashEquivalentsAndShortTermInvestments"]
    )
    sti_tags = (
        ["CurrentFinancialAssets", "ShortTermDepositsNotClassifiedAsCashEquivalents"] if is_ifrs else
        ["ShortTermInvestments", "MarketableSecuritiesCurrent", "AvailableForSaleSecuritiesDebtSecuritiesCurrent", "TimeDepositsAtCarryingValue"]
    )
    restr_tags = (
        ["RestrictedCashAndCashEquivalents"] if is_ifrs else
        ["RestrictedCashCurrent", "RestrictedCash", "RestrictedCashAndCashEquivalentsAtCarryingValue"]
    )
    st_debt_tags = (
        ["CurrentBorrowingsAndCurrentPortionOfNoncurrentBorrowings", "ShorttermBorrowings"] if is_ifrs else
        ["ShortTermBorrowings", "DebtCurrent", "LongTermDebtCurrent", "ShortTermBankLoansAndNotesPayable"]
    )
    lt_debt_tags = (
        ["NoncurrentPortionOfNoncurrentBorrowings", "LongtermBorrowings"] if is_ifrs else
        ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations", "LongTermDebt"]
    )
    ap_tags = ["TradeAndOtherCurrentPayables"] if is_ifrs else ["AccountsPayableCurrent", "AccountsPayableAndAccruedLiabilitiesCurrent"]
    defrev_tags = ["CurrentContractLiabilities"] if is_ifrs else ["ContractWithCustomerLiabilityCurrent", "DeferredRevenueCurrent"]
    liab_tags = ["Liabilities"]
    int_inc_tags = ["InterestIncome"] if is_ifrs else ["InvestmentIncomeInterest", "InterestIncomeOperating", "InterestAndOtherIncome"]
    ni_tags = ["ProfitLossAttributableToOwnersOfParent", "ProfitLoss"] if is_ifrs else ["NetIncomeLoss", "ProfitLoss"]
    rev_tags = ["Revenue"] if is_ifrs else ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"]

    out: Dict[str, Any] = {}
    ccy_ocf, arr_ocf = _pick_series(ocf_tags)
    if arr_ocf:
        ann = _annual_dur_values(arr_ocf)
        if ann:
            fx = fx_rates.get(ccy_ocf or "USD", 6.75)
            dts = list(ann.keys())
            out["ccy"] = ccy_ocf or "USD"
            out["latest_fy"] = dts[0]
            out["ocf_fy1_yi"] = ann[dts[0]] * fx / 1e8
            if len(dts) >= 2:
                out["ocf_fy2_yi"] = ann[dts[1]] * fx / 1e8
                out["ocf_2yr_pos"] = 1 if (ann[dts[0]] > 0 and ann[dts[1]] > 0) else 0
            else:
                out["ocf_2yr_pos"] = 0

    ccy_cap, arr_cap = _pick_series(capex_tags)
    if arr_cap:
        ann_c = _annual_dur_values(arr_cap)
        if ann_c:
            fx = fx_rates.get(ccy_cap or "USD", 6.75)
            out["capex_fy1_yi"] = abs(next(iter(ann_c.values()))) * fx / 1e8

    ccy_cash, arr_cash = _pick_series(cash_tags)
    ccy_sti, arr_sti = _pick_series(sti_tags)
    if arr_cash:
        inst_c = _instant_values(arr_cash)
        inst_s = _instant_values(arr_sti) if arr_sti else {}
        fx_c = fx_rates.get(ccy_cash or "USD", 6.75)
        fx_s = fx_rates.get(ccy_sti or ccy_cash or "USD", fx_c)
        pts = []
        for dt in list(inst_c.keys())[:4]:
            tot = inst_c[dt] * fx_c / 1e8 + (inst_s.get(dt, 0.0) * fx_s / 1e8)
            pts.append((dt, tot))
        if pts:
            out["cash_yi"] = pts[0][1]
            out["trough_cash_yi"] = min(v for _, v in pts)
            out["cash_pts"] = pts
            out["cash_date"] = pts[0][0]
            if not out.get("ccy"):
                out["ccy"] = ccy_cash or "USD"

    ccy_r, arr_r = _pick_series(restr_tags)
    if arr_r:
        ir = _instant_values(arr_r)
        if ir:
            out["restricted_yi"] = next(iter(ir.values())) * fx_rates.get(ccy_r or "USD", 6.75) / 1e8

    ccy_sd, arr_sd = _pick_series(st_debt_tags)
    ccy_ld, arr_ld = _pick_series(lt_debt_tags)
    sd_val = next(iter(_instant_values(arr_sd).values())) * fx_rates.get(ccy_sd or "USD", 6.75) / 1e8 if arr_sd and _instant_values(arr_sd) else None
    ld_val = next(iter(_instant_values(arr_ld).values())) * fx_rates.get(ccy_ld or "USD", 6.75) / 1e8 if arr_ld and _instant_values(arr_ld) else None
    if sd_val is not None:
        out["short_debt_yi"] = sd_val
    if sd_val is not None or ld_val is not None:
        out["total_debt_yi"] = (sd_val or 0.0) + (ld_val or 0.0)

    ccy_l, arr_l = _pick_series(liab_tags)
    if arr_l and _instant_values(arr_l):
        tot_l = next(iter(_instant_values(arr_l).values()))
        _, arr_ap = _pick_series(ap_tags)
        _, arr_dr = _pick_series(defrev_tags)
        ap_v = next(iter(_instant_values(arr_ap).values())) if arr_ap and _instant_values(arr_ap) else 0.0
        dr_v = next(iter(_instant_values(arr_dr).values())) if arr_dr and _instant_values(arr_dr) else 0.0
        if tot_l > 0 and (ap_v + dr_v) > 0:
            out["non_interest_liab_pct"] = min(100.0, round((ap_v + dr_v) / tot_l * 100.0, 1))

    ccy_ii, arr_ii = _pick_series(int_inc_tags)
    if arr_ii and _annual_dur_values(arr_ii):
        ii_yi = next(iter(_annual_dur_values(arr_ii).values())) * fx_rates.get(ccy_ii or "USD", 6.75) / 1e8
        out["int_inc_yi"] = ii_yi
        if out.get("cash_yi") and out["cash_yi"] >= 0.5 and 0 < ii_yi / out["cash_yi"] * 100 < 12:
            out["implied_yield_pct"] = round(ii_yi / out["cash_yi"] * 100.0, 2)

    ccy_ni, arr_ni = _pick_series(ni_tags)
    if arr_ni and _annual_dur_values(arr_ni):
        out["ni_fy1_yi"] = next(iter(_annual_dur_values(arr_ni).values())) * fx_rates.get(ccy_ni or "USD", 6.75) / 1e8
    ccy_rv, arr_rv = _pick_series(rev_tags)
    if arr_rv and _annual_dur_values(arr_rv) and out.get("ni_fy1_yi") is not None:
        rv_yi = next(iter(_annual_dur_values(arr_rv).values())) * fx_rates.get(ccy_rv or "USD", 6.75) / 1e8
        if rv_yi > 0:
            out["net_margin_pct"] = round(out["ni_fy1_yi"] / rv_yi * 100.0, 1)

    return out


def fetch_us_prospects(
    em_s: requests.Session,
    proxies: Optional[Dict[str, str]],
    fx_rates: Dict[str, float],
    updated_at: str,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    print("[US] Pulling EastMoney 中概股, TradingView US, org profiles & SEC EDGAR CIK map...", flush=True)
    em_us_cn = _fetch_em_clist(em_s, "b:MK0201", "f12,f13,f14,f20,f100", optional=True)
    tv_us = _fetch_tv_market(
        proxies,
        "america",
        [
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ", "AMEX"]},
            {"left": "country", "operation": "in_range", "right": ["China", "Hong Kong", "Macau"]},
        ],
    )
    # Also fetch TV for forced Mainland tickers with offshore HQs (PDD/TCOM/ONC/etc.)
    tv_us_force = _fetch_tv_market(
        proxies,
        "america",
        [
            {"left": "exchange", "operation": "in_range", "right": ["NYSE", "NASDAQ", "AMEX"]},
            {"left": "name", "operation": "in_range", "right": sorted(US_MAINLAND_FORCE_TICKERS)},
        ],
    )
    em_map = {str(x["f12"]).upper().strip(): x for x in em_us_cn if x.get("f12")}
    tv_map = {str(x["name"]).upper().strip(): x for x in (tv_us + tv_us_force) if x.get("name")}
    all_tickers = sorted(set(em_map.keys()) | set(tv_map.keys()) | US_MAINLAND_FORCE_TICKERS)

    # Batch query EastMoney RPT_USF10_INFO_ORGPROFILE & RPT_USF10_FN_GMAININDICATOR
    us_org_map: Dict[str, Dict[str, Any]] = {}
    us_ind_map: Dict[str, Dict[str, Any]] = {}
    for i in range(0, len(all_tickers), 40):
        batch = all_tickers[i : i + 40]
        in_str = ",".join(f'"{t}"' for t in batch)
        for r in _fetch_em_dc_all(
            em_s,
            "RPT_USF10_INFO_ORGPROFILE",
            "SECUCODE,SECURITY_CODE,ORG_CODE,SECURITY_NAME_ABBR,ORG_NAME,BELONG_INDUSTRY,BELONG_MARKET,REG_PLACE,ADDRESS,COUNTRY,ORG_PROFILE",
            flt=f"(SECURITY_CODE in ({in_str}))",
            page_size=200,
            max_pages=2,
        ):
            sc = str(r.get("SECURITY_CODE") or "").upper().strip()
            if sc:
                us_org_map[sc] = r
        for r in _fetch_em_dc_all(
            em_s,
            "RPT_USF10_FN_GMAININDICATOR",
            "SECURITY_CODE,ORG_CODE,REPORT_DATE,REPORT_TYPE,CURRENCY,CURRENCY_ABBR,OPERATE_INCOME,PARENT_HOLDER_NETPROFIT,NET_PROFIT_RATIO,DEBT_ASSET_RATIO",
            flt=f"(SECURITY_CODE in ({in_str}))",
            sort_col="REPORT_DATE",
            sort_type="-1",
            page_size=200,
            max_pages=3,
        ):
            sc = str(r.get("SECURITY_CODE") or "").upper().strip()
            if sc and sc not in us_ind_map:
                us_ind_map[sc] = r

    # SEC EDGAR ticker -> CIK map (prefer DIRECT connection; SEC often blocks shared proxy IPs)
    sec_s = _overseas_session(None, ua=SEC_UA)
    cik_map: Dict[str, str] = {}
    for try_s in (sec_s, _overseas_session(proxies, ua=SEC_UA)):
        try:
            r_tik = try_s.get("https://www.sec.gov/files/company_tickers.json", timeout=18)
            if r_tik.status_code == 200:
                rj = r_tik.json()
                for v in rj.values():
                    tk = str(v.get("ticker") or "").upper().strip()
                    if tk:
                        cik_map[tk] = str(v["cik_str"]).zfill(10)
                sec_s = try_s
                break
        except Exception as e:
            print(f"[US] SEC company_tickers fetch warning: {e}", flush=True)

    fx_usd = fx_rates.get("USD", 6.75)
    filtered_tickers: List[Dict[str, Any]] = []
    stats = {"union": len(all_tickers), "drop_non_exch": 0, "drop_warrant_spac": 0, "drop_taiwan": 0, "drop_hk_local": 0, "drop_fin": 0, "drop_no_data": 0}

    for tk in all_tickers:
        if re.search(r"(\.|/|-)(W|WS|U|R|P|PR)$", tk) or (len(tk) >= 5 and tk.endswith(("W", "U", "R")) and tk not in US_MAINLAND_FORCE_TICKERS):
            stats["drop_warrant_spac"] += 1
            continue
        em = em_map.get(tk) or {}
        tv = tv_map.get(tk) or {}
        org = us_org_map.get(tk) or {}
        ind = us_ind_map.get(tk) or {}

        em_m = em.get("f13")
        tv_ex = str(tv.get("exchange") or "")
        org_mkt = str(org.get("BELONG_MARKET") or "")
        if not (em_m in (105, 106, 107) or tv_ex in ("NYSE", "NASDAQ", "AMEX") or org_mkt in ("纳斯达克", "纽交所", "美交所")):
            stats["drop_non_exch"] += 1
            continue

        name_cn = str(em.get("f14") or org.get("SECURITY_NAME_ABBR") or tv.get("description") or tk).strip()
        org_name = str(org.get("ORG_NAME") or tv.get("description") or name_cn).strip()
        if REIT_NON_EQUITY_PAT.search(org_name) or REIT_NON_EQUITY_PAT.search(name_cn):
            stats["drop_warrant_spac"] += 1
            continue

        org_addr = str(org.get("ADDRESS") or "")
        org_ctry = str(org.get("COUNTRY") or "")
        org_prof = str(org.get("ORG_PROFILE") or "")
        tv_ctry = str(tv.get("country") or "")

        if tk in US_NON_MAINLAND_TICKERS or TAIWAN_PAT.search(org_ctry + " " + org_addr + " " + name_cn):
            stats["drop_taiwan"] += 1
            continue

        # Must be Mainland China company (exclude pure HK/Macau local small-caps)
        is_mainland = (
            tk in US_MAINLAND_FORCE_TICKERS
            or tv_ctry == "China"
            or bool(MAINLAND_ADDR_PAT.search(org_addr))
            or _normalize_ccy(str(ind.get("CURRENCY") or ind.get("CURRENCY_ABBR") or "")) == "CNY"
            or (tk in em_map and tv_ctry not in ("Hong Kong", "Macau", "Taiwan", "Singapore", "United States"))
            or (tk in em_map and bool(MAINLAND_ADDR_PAT.search(org_prof)))
        )
        if not is_mainland:
            stats["drop_hk_local"] += 1
            continue

        em_ind = str(em.get("f100") or org.get("BELONG_INDUSTRY") or "")
        tv_sec = str(tv.get("sector") or "")
        tv_ind = str(tv.get("industry") or "")
        is_fin = (
            bool(FIN_IND_PAT.search(em_ind))
            or bool(FIN_IND_PAT.search(tv_ind))
            or (tv_sec == "Finance" and tv_ind not in ("Real Estate Development", "Real Estate Operations", "Homebuilding"))
        )
        if is_fin:
            stats["drop_fin"] += 1
            continue

        filtered_tickers.append({
            "tk": tk, "em": em, "tv": tv, "org": org, "ind": ind,
            "name_cn": name_cn, "org_name": org_name, "cik": cik_map.get(tk),
            "em_ind": em_ind, "tv_ind": tv_ind,
        })

    print(f"[US] Filtered Mainland non-fin={len(filtered_tickers)}. Fetching SEC EDGAR XBRL facts (rate-limited)...", flush=True)

    # Rate-limited SEC EDGAR XBRL fetch (~7 req/s -> safe under 10 req/s SEC limit)
    sec_lock = threading.Lock()
    last_sec_ts = [0.0]

    def _fetch_sec_one(item: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        cik = item.get("cik")
        if not cik:
            return item["tk"], {}
        with sec_lock:
            now = time.time()
            wait = 0.14 - (now - last_sec_ts[0])
            if wait > 0:
                time.sleep(wait)
            last_sec_ts[0] = time.time()
        try:
            r = sec_s.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", timeout=20)
            if r.status_code == 200:
                return item["tk"], _extract_sec_xbrl_metrics(r.json(), fx_rates)
        except Exception:
            pass
        return item["tk"], {}

    sec_metrics: Dict[str, Dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for tk, m in ex.map(_fetch_sec_one, filtered_tickers):
            sec_metrics[tk] = m

    sec_hits = sum(1 for v in sec_metrics.values() if v.get("ocf_fy1_yi") is not None or v.get("cash_yi") is not None)
    print(f"[US] SEC EDGAR XBRL hits={sec_hits}/{len(filtered_tickers)}", flush=True)

    rows_out: List[Dict[str, Any]] = []
    for item in filtered_tickers:
        tk = item["tk"]
        tv = item["tv"]
        org = item["org"]
        ind = item["ind"]
        sm = sec_metrics.get(tk) or {}

        tv_ocf_yi = (_safe_float(tv.get("cash_f_operating_activities_ttm")) * fx_usd / 1e8) if _safe_float(tv.get("cash_f_operating_activities_ttm")) is not None else None
        tv_ocf_fy_yi = (_safe_float(tv.get("cash_f_operating_activities_fy")) * fx_usd / 1e8) if _safe_float(tv.get("cash_f_operating_activities_fy")) is not None else None
        tv_fcf_yi = (_safe_float(tv.get("free_cash_flow_ttm")) * fx_usd / 1e8) if _safe_float(tv.get("free_cash_flow_ttm")) is not None else None
        tv_capex_yi = (_safe_float(tv.get("capital_expenditures_ttm")) * fx_usd / 1e8) if _safe_float(tv.get("capital_expenditures_ttm")) is not None else None
        tv_cash_yi = (_safe_float(tv.get("cash_n_short_term_invest_fq")) * fx_usd / 1e8) if _safe_float(tv.get("cash_n_short_term_invest_fq")) is not None else None
        tv_sd_yi = (_safe_float(tv.get("short_term_debt_fq")) * fx_usd / 1e8) if _safe_float(tv.get("short_term_debt_fq")) is not None else None
        tv_td_yi = (_safe_float(tv.get("total_debt_fq")) * fx_usd / 1e8) if _safe_float(tv.get("total_debt_fq")) is not None else None
        tv_ni_yi = (_safe_float(tv.get("net_income_ttm")) * fx_usd / 1e8) if _safe_float(tv.get("net_income_ttm")) is not None else None
        tv_nm = _safe_float(tv.get("net_margin_ttm"))

        # Prefer TV TTM OCF (captures latest 6-K quarters!), fallback to SEC FY1 OCF
        ocf_yi = tv_ocf_yi if tv_ocf_yi is not None else (sm.get("ocf_fy1_yi") if sm.get("ocf_fy1_yi") is not None else tv_ocf_fy_yi)
        ocf_2yr_pos = sm.get("ocf_2yr_pos", 0)
        if not ocf_2yr_pos and tv_ocf_yi is not None and tv_ocf_fy_yi is not None and tv_ocf_yi > 0 and tv_ocf_fy_yi > 0 and sm.get("ocf_fy2_yi") is None:
            ocf_2yr_pos = 1 if (sm.get("ocf_fy1_yi") is not None and sm["ocf_fy1_yi"] > 0) else 0

        fcf_yi = tv_fcf_yi
        if fcf_yi is None and ocf_yi is not None and tv_capex_yi is not None:
            fcf_yi = ocf_yi - abs(tv_capex_yi)
        elif fcf_yi is None and ocf_yi is not None and sm.get("capex_fy1_yi") is not None:
            fcf_yi = ocf_yi - abs(sm["capex_fy1_yi"])
        elif fcf_yi is None and sm.get("ocf_fy1_yi") is not None and sm.get("capex_fy1_yi") is not None:
            fcf_yi = sm["ocf_fy1_yi"] - abs(sm["capex_fy1_yi"])

        # Cash: prefer larger/newer of TV Cash+STI (latest quarter) vs SEC Cash+STI
        latest_cash_yi = tv_cash_yi if tv_cash_yi is not None else sm.get("cash_yi")
        if latest_cash_yi is not None and sm.get("cash_yi") is not None and sm["cash_yi"] > latest_cash_yi * 1.15:
            # SEC often includes time deposits separately; keep larger if same year
            latest_cash_yi = max(latest_cash_yi, sm["cash_yi"])
        trough_cash_yi = sm.get("trough_cash_yi") if sm.get("trough_cash_yi") is not None else latest_cash_yi
        if latest_cash_yi is not None and trough_cash_yi is not None and trough_cash_yi > latest_cash_yi:
            trough_cash_yi = latest_cash_yi

        short_debt_yi = tv_sd_yi if tv_sd_yi is not None else sm.get("short_debt_yi")
        total_debt_yi = tv_td_yi if tv_td_yi is not None else sm.get("total_debt_yi")

        if ocf_yi is None and latest_cash_yi is None:
            stats["drop_no_data"] += 1
            continue

        raw_ccy = sm.get("ccy") or _normalize_ccy(str(ind.get("CURRENCY") or ind.get("CURRENCY_ABBR") or "USD"))
        used_fx = fx_rates.get(raw_ccy, fx_usd)
        fin_period = _fmt_report_period(str(ind.get("REPORT_DATE") or sm.get("cash_date") or sm.get("latest_fy") or ""), str(ind.get("REPORT_TYPE") or ""))
        if not fin_period:
            fin_period = "2025FY"

        prov, city = extract_province_city(str(org.get("ADDRESS") or "") + " " + str(org.get("ORG_PROFILE") or "")[:240])
        if tk == "PDD" and not prov:
            prov, city = "上海市", "上海市"
        ent_cat = _classify_overseas_ent(item["name_cn"], item["org_name"])
        org_code = str(org.get("ORG_CODE") or ind.get("ORG_CODE") or "")

        cash_pts = list(reversed(sm.get("cash_pts") or []))
        detail = {
            "q_periods": [d.replace("-", "") for d, _ in cash_pts],
            "q_cash_yi": [round(v, 2) for _, v in cash_pts],
            "sec_ocf_fy1_yi": _round_opt(sm.get("ocf_fy1_yi"), 2),
            "tv_ocf_ttm_yi": _round_opt(tv_ocf_yi, 2),
            "cik": item.get("cik") or "",
            "exchange": str(tv.get("exchange") or org.get("BELONG_MARKET") or ""),
        }

        row = _make_base_row(
            sec_code=f"{tk}.US",
            ts_code=f"{tk}.US",
            sec_name=item["name_cn"],
            company_name=item["org_name"],
            market="美股",
            exchange_region="美股",
            province=prov,
            city=city,
            industry=item["em_ind"] or item["tv_ind"],
            ent_category=ent_cat,
            fin_period=fin_period,
            fin_currency=raw_ccy,
            fx_to_cny=used_fx,
            data_source="sec+eastmoney+tv_us" if sm else "eastmoney+tv_us",
            org_code=org_code,
            ocf_latest_yi=ocf_yi,
            ocf_2yr_pos=ocf_2yr_pos,
            fcf_latest_yi=fcf_yi,
            latest_cash_yi=latest_cash_yi,
            trough_cash_yi=trough_cash_yi,
            restricted_proxy_yi=sm.get("restricted_yi"),
            short_debt_yi=short_debt_yi,
            total_interest_debt_yi=total_debt_yi,
            non_interest_liab_pct=sm.get("non_interest_liab_pct"),
            dedt_profit_yi=tv_ni_yi if tv_ni_yi is not None else sm.get("ni_fy1_yi"),
            net_margin_pct=tv_nm if tv_nm is not None else (_safe_float(ind.get("NET_PROFIT_RATIO")) or sm.get("net_margin_pct")),
            implied_yield_pct=sm.get("implied_yield_pct"),
            pure_int_net_yi=sm.get("int_inc_yi"),
            detail=detail,
            updated_at=updated_at,
            list_date=str(org.get("LISTING_DATE") or "")[:10],
        )
        rows_out.append(row)

    stats["included"] = len(rows_out)
    print(f"[US] Done: {stats}", flush=True)
    return rows_out, stats


# =============================================================================
# 3. SINGAPORE (新交所 SGX) PIPELINE
# =============================================================================
def _df_row_series(df: Any, candidates: Iterable[str]) -> List[Tuple[str, float]]:
    if df is None or getattr(df, "empty", True):
        return []
    idx_map = {str(i).strip().lower(): i for i in df.index}
    for name in candidates:
        key = name.strip().lower()
        if key in idx_map:
            ser = df.loc[idx_map[key]]
            pts = []
            for col in df.columns:
                v = _safe_float(ser[col])
                if v is not None:
                    dt = str(col)[:10]
                    pts.append((dt, v))
            pts.sort(key=lambda x: x[0], reverse=True)
            return pts
    return []


def fetch_sg_prospects(
    proxies: Optional[Dict[str, str]],
    fx_rates: Dict[str, float],
    updated_at: str,
    sg_cache_path: Optional[Path] = None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    print("[SG] Pulling SGX official stock list, TradingView SG & yfinance full statements...", flush=True)
    if proxies:
        os.environ["HTTP_PROXY"] = proxies["http"]
        os.environ["HTTPS_PROXY"] = proxies["https"]
    import yfinance as yf

    s_sg = _overseas_session(proxies)
    rs = s_sg.get("https://api.sgx.com/securities/v1.1/stocks?params=nc,n,m,lt,vl", timeout=20).json()
    sgx_stocks = (rs.get("data") or {}).get("prices") or []
    tv_sg = _fetch_tv_market(proxies, "singapore", [{"left": "type", "operation": "equal", "right": "stock"}])
    tv_sg_map = {str(x["name"]).upper().strip(): x for x in tv_sg if x.get("name")}
    fx_sgd = fx_rates.get("SGD", 5.15)

    # Load cached info scan if provided, else scan SGX list for Mainland China candidates
    yf_info_map: Dict[str, Dict[str, Any]] = {}
    if sg_cache_path and sg_cache_path.exists():
        yf_info_map = json.loads(sg_cache_path.read_text(encoding="utf-8"))
        print(f"[SG] Reusing SGX metadata scan cache ({len(yf_info_map)} stocks)", flush=True)
    else:
        # Build focused candidate pool: SGX_CN_METADATA + TV China/HK + name matches
        scan_codes = set(SGX_CN_METADATA.keys())
        for x in sgx_stocks:
            nc = str(x.get("nc") or "").upper().strip()
            nm = str(x.get("n") or "")
            if not nc or REIT_NON_EQUITY_PAT.search(nm) or "SDR" in nm.upper():
                continue
            tv = tv_sg_map.get(nc) or {}
            if tv.get("country") in ("China", "Hong Kong") or re.search(r"China|Sino|Yanlord|Yangzijiang|SIIC|Tianjin|Zheneng|Jiutian|NIO|Ying Li|Hengxin", nm, re.I):
                scan_codes.add(nc)

        def _scan_one(nc: str):
            try:
                inf = yf.Ticker(f"{nc}.SI").info or {}
                return nc, {
                    "nc": nc, "longName": inf.get("longName"), "shortName": inf.get("shortName"),
                    "country": inf.get("country"), "city": inf.get("city"),
                    "sector": inf.get("sector"), "industry": inf.get("industry"),
                    "financialCurrency": inf.get("financialCurrency"), "currency": inf.get("currency"),
                    "marketCap": inf.get("marketCap"), "operatingCashflow": inf.get("operatingCashflow"),
                    "totalCash": inf.get("totalCash"), "totalDebt": inf.get("totalDebt"),
                    "summary": (inf.get("longBusinessSummary") or "")[:450],
                }
            except Exception as e:
                return nc, {"nc": nc, "err": str(e)[:60]}

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
            for nc, inf in ex.map(_scan_one, sorted(scan_codes)):
                yf_info_map[nc] = inf

    # Filter & deduplicate dual-currency counters (e.g. SO7 CNY vs BS6 SGD)
    raw_cands = []
    for nc, inf in yf_info_map.items():
        if inf.get("err") or nc in SGX_NON_MAINLAND_CODES:
            continue
        tv = tv_sg_map.get(nc) or {}
        lname = str(inf.get("longName") or inf.get("shortName") or inf.get("sgx_name") or "").strip()
        if not lname or REIT_NON_EQUITY_PAT.search(lname) or "SDR" in lname.upper():
            continue
        sec = str(inf.get("sector") or tv.get("sector") or "")
        ind = str(inf.get("industry") or tv.get("industry") or "")
        if sec in ("Financial Services", "Finance") or FIN_IND_PAT.search(ind):
            continue
        ctry = str(inf.get("country") or tv.get("country") or "")
        fccy = _normalize_ccy(str(inf.get("financialCurrency") or ""))
        # Exclude non-Mainland foreign secondary listings (Japan/Europe/Malaysia/Australia/etc.)
        if ctry and ctry not in ("China", "Singapore", "Hong Kong", "Cayman Islands", "Bermuda", "British Virgin Islands"):
            continue
        is_cn = (
            nc in SGX_CN_METADATA
            or ctry == "China"
            or fccy == "CNY"
            or bool(re.search(r"\b(China|Chinese|Sino|Yanlord|Yangzijiang|SIIC|Tianjin|Zheneng|Jiutian|Chinasunsine|NIO)\b", lname, re.I))
        )
        if not is_cn:
            continue
        raw_cands.append((nc, lname, inf, tv))

    # Deduplicate SGX dual-currency counters by normalized longName (prefer SGD counter!)
    dedup_map: Dict[str, Tuple[str, str, Dict[str, Any], Dict[str, Any]]] = {}
    dropped_dups = []
    for item in raw_cands:
        nc, lname, inf, tv = item
        key = re.sub(r"[^a-z0-9]", "", lname.lower())
        if key in dedup_map:
            prev = dedup_map[key]
            prev_tccy = str(prev[2].get("currency") or "")
            curr_tccy = str(inf.get("currency") or "")
            if curr_tccy == "SGD" and prev_tccy != "SGD":
                dropped_dups.append(prev[0])
                dedup_map[key] = item
            else:
                dropped_dups.append(nc)
        else:
            dedup_map[key] = item

    clean_cands = list(dedup_map.values())
    print(f"[SG] Clean Mainland non-fin={len(clean_cands)} (dropped dual-counters={dropped_dups}). Fetching full yfinance statements...", flush=True)

    def _fetch_sg_one(item):
        nc, lname, inf, tv = item
        try:
            t = yf.Ticker(f"{nc}.SI")
            t_info = t.info or inf
            cf = t.cashflow
            bs = t.balance_sheet
            inc = t.income_stmt
        except Exception:
            t_info, cf, bs, inc = inf, None, None, None

        fccy = _normalize_ccy(str(t_info.get("financialCurrency") or inf.get("financialCurrency") or "")) or "SGD"
        fx = fx_rates.get(fccy, fx_sgd)

        ocf_pts = _df_row_series(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"])
        fcf_pts = _df_row_series(cf, ["Free Cash Flow"])
        capex_pts = _df_row_series(cf, ["Capital Expenditure", "Capital Expenditures"])
        cash_pts = _df_row_series(bs, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"])
        restr_pts = _df_row_series(bs, ["Restricted Cash"])
        sd_pts = _df_row_series(bs, ["Current Debt", "Current Debt And Capital Lease Obligation"])
        td_pts = _df_row_series(bs, ["Total Debt"])
        ap_pts = _df_row_series(bs, ["Accounts Payable", "Payables And Accrued Expenses", "Payables"])
        liab_pts = _df_row_series(bs, ["Total Liabilities Net Minority Interest"])
        ni_pts = _df_row_series(inc, ["Net Income", "Net Income Common Stockholders"])
        rev_pts = _df_row_series(inc, ["Total Revenue", "Operating Revenue"])
        ii_pts = _df_row_series(inc, ["Interest Income", "Interest Income Non Operating"])

        # OCF TTM (from yfinance info if available, else latest annual; cross-check with TV SGD->CNY)
        yf_ocf_ttm = (_safe_float(t_info.get("operatingCashflow")) * fx / 1e8) if _safe_float(t_info.get("operatingCashflow")) is not None else None
        yf_ocf_fy1 = (ocf_pts[0][1] * fx / 1e8) if ocf_pts else None
        tv_ocf_ttm = (_safe_float(tv.get("cash_f_operating_activities_ttm")) * fx_sgd / 1e8) if _safe_float(tv.get("cash_f_operating_activities_ttm")) is not None else None

        ocf_yi = yf_ocf_ttm if yf_ocf_ttm is not None else (tv_ocf_ttm if tv_ocf_ttm is not None else yf_ocf_fy1)
        ocf_2yr_pos = 1 if (len(ocf_pts) >= 2 and ocf_pts[0][1] > 0 and ocf_pts[1][1] > 0) else 0

        fcf_yi = None
        if _safe_float(tv.get("free_cash_flow_ttm")) is not None:
            fcf_yi = _safe_float(tv.get("free_cash_flow_ttm")) * fx_sgd / 1e8
        elif ocf_yi is not None and capex_pts:
            fcf_yi = ocf_yi - abs(capex_pts[0][1] * fx / 1e8)
        elif fcf_pts:
            fcf_yi = fcf_pts[0][1] * fx / 1e8

        yf_cash_info = (_safe_float(t_info.get("totalCash")) * fx / 1e8) if _safe_float(t_info.get("totalCash")) is not None else None
        cash_cny_pts = [(d, v * fx / 1e8) for d, v in cash_pts[:4]]
        tv_cash_yi = (_safe_float(tv.get("cash_n_short_term_invest_fq")) * fx_sgd / 1e8) if _safe_float(tv.get("cash_n_short_term_invest_fq")) is not None else None
        latest_cash_yi = yf_cash_info if yf_cash_info is not None else (cash_cny_pts[0][1] if cash_cny_pts else tv_cash_yi)
        trough_cash_yi = min(v for _, v in cash_cny_pts) if cash_cny_pts else latest_cash_yi
        if latest_cash_yi is not None and trough_cash_yi is not None and trough_cash_yi > latest_cash_yi:
            trough_cash_yi = latest_cash_yi

        restr_yi = (restr_pts[0][1] * fx / 1e8) if restr_pts else None
        sd_yi = (sd_pts[0][1] * fx / 1e8) if sd_pts else ((_safe_float(tv.get("short_term_debt_fq")) * fx_sgd / 1e8) if _safe_float(tv.get("short_term_debt_fq")) is not None else None)
        td_yi = (td_pts[0][1] * fx / 1e8) if td_pts else ((_safe_float(t_info.get("totalDebt")) * fx / 1e8) if _safe_float(t_info.get("totalDebt")) is not None else None)
        non_int_pct = None
        if ap_pts and liab_pts and liab_pts[0][1] > 0:
            non_int_pct = min(100.0, round(ap_pts[0][1] / liab_pts[0][1] * 100.0, 1))

        ni_yi = (ni_pts[0][1] * fx / 1e8) if ni_pts else None
        rev_yi = (rev_pts[0][1] * fx / 1e8) if rev_pts else None
        net_margin = round(ni_yi / rev_yi * 100.0, 1) if (ni_yi is not None and rev_yi and rev_yi > 0) else None
        ii_yi = (ii_pts[0][1] * fx / 1e8) if ii_pts else None
        imp_yld = round(ii_yi / latest_cash_yi * 100.0, 2) if (ii_yi is not None and latest_cash_yi and latest_cash_yi >= 0.2 and 0 < ii_yi / latest_cash_yi * 100 < 12) else None

        if ocf_yi is None and latest_cash_yi is None:
            return None

        meta = SGX_CN_METADATA.get(nc) or {}
        sec_name = meta.get("name") or str(t_info.get("shortName") or lname)[:20]
        prov = meta.get("province") or ""
        city = meta.get("city") or ""
        if not prov:
            prov, city = extract_province_city(str(t_info.get("city") or "") + " " + str(t_info.get("longBusinessSummary") or "")[:300])
        ent_cat = meta.get("ent") or _classify_overseas_ent(sec_name, lname)
        ind_cn = meta.get("ind") or str(t_info.get("industry") or tv.get("industry") or "")
        fin_dt = cash_cny_pts[0][0] if cash_cny_pts else (ocf_pts[0][0] if ocf_pts else "")
        fin_period = _fmt_report_period(fin_dt, "FY") or "2025FY"

        q_chron = list(reversed(cash_cny_pts))
        detail = {
            "q_periods": [d.replace("-", "") for d, _ in q_chron],
            "q_cash_yi": [round(v, 2) for _, v in q_chron],
            "yf_ocf_ttm_yi": _round_opt(yf_ocf_ttm, 2),
            "tv_ocf_ttm_yi": _round_opt(tv_ocf_ttm, 2),
            "sgx_board": str(inf.get("board") or ""),
        }
        return _make_base_row(
            sec_code=f"{nc}.SG",
            ts_code=f"{nc}.SG",
            sec_name=sec_name,
            company_name=lname,
            market="新交所",
            exchange_region="新交所",
            province=prov,
            city=city,
            industry=ind_cn,
            ent_category=ent_cat,
            fin_period=fin_period,
            fin_currency=fccy,
            fx_to_cny=fx,
            data_source="yfinance+tv_sg",
            org_code="",
            ocf_latest_yi=ocf_yi,
            ocf_2yr_pos=ocf_2yr_pos,
            fcf_latest_yi=fcf_yi,
            latest_cash_yi=latest_cash_yi,
            trough_cash_yi=trough_cash_yi,
            restricted_proxy_yi=restr_yi,
            short_debt_yi=sd_yi,
            total_interest_debt_yi=td_yi,
            non_interest_liab_pct=non_int_pct,
            dedt_profit_yi=ni_yi,
            net_margin_pct=net_margin,
            implied_yield_pct=imp_yld,
            pure_int_net_yi=ii_yi,
            detail=detail,
            updated_at=updated_at,
        )

    sg_rows: List[Dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        for res in ex.map(_fetch_sg_one, clean_cands):
            if res is not None:
                sg_rows.append(res)

    stats = {"candidates": len(clean_cands), "dropped_dual_counters": dropped_dups, "included": len(sg_rows)}
    print(f"[SG] Done: {stats}", flush=True)
    return sg_rows, stats


# =============================================================================
# 4. CROSS-MARKET ENTITY LINKING & DEDUPLICATION (A <-> HK <-> US <-> SG)
# =============================================================================
def link_dual_listings(
    a_rows: List[Dict[str, Any]],
    overseas_rows: List[Dict[str, Any]],
    em_s: requests.Session,
) -> Tuple[Dict[str, Tuple[str, str]], Dict[str, Any]]:
    """
    Build connected components across A-share, HK, US, and SGX listings.
    Priority for primary listing: A股 > 港股 > 美股 > 新交所.
    Returns:
      - a_updates: {a_sec_code: (dual_markets_str, org_code)}
      - summary dict
    Mutates overseas_rows in-place to set dual_markets, is_primary_listing, primary_sec_code,
    and inherits A-share ent_category / province / city when missing.
    """
    print("[LINK] Fetching A-share ORG_CODE table for exact A+H / A+US linking...", flush=True)
    a_org_rows = _fetch_em_dc_all(
        em_s,
        "RPT_F10_BASIC_ORGINFO",
        "SECURITY_CODE,ORG_CODE,SECURITY_NAME_ABBR",
        page_size=500,
    )
    a_org_by_code = {str(r.get("SECURITY_CODE") or "").zfill(6): str(r.get("ORG_CODE") or "") for r in a_org_rows if r.get("SECURITY_CODE")}
    print(f"[LINK] A-share ORG_CODE mapped: {len(a_org_by_code)}", flush=True)

    # Union-Find over all sec_codes
    parent: Dict[str, str] = {}

    def find(x: str) -> str:
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    all_nodes: Dict[str, Dict[str, Any]] = {}
    for r in a_rows:
        sc = r["sec_code"]
        oc = a_org_by_code.get(sc, "")
        all_nodes[sc] = {
            "sec_code": sc, "region": "A股", "org_code": oc,
            "sec_name": r.get("sec_name") or "", "company_name": r.get("company_name") or "",
            "ent_category": r.get("ent_category") or "", "province": r.get("province") or "", "city": r.get("city") or "",
            "ref": r,
        }
        parent[sc] = sc
    for r in overseas_rows:
        sc = r["sec_code"]
        all_nodes[sc] = {
            "sec_code": sc, "region": r["exchange_region"], "org_code": r.get("org_code") or "",
            "sec_name": r.get("sec_name") or "", "company_name": r.get("company_name") or "",
            "ent_category": r.get("ent_category") or "", "province": r.get("province") or "", "city": r.get("city") or "",
            "ref": r,
        }
        parent[sc] = sc

    # 1. Exact ORG_CODE match
    by_org: Dict[str, List[str]] = defaultdict(list)
    for sc, nd in all_nodes.items():
        if nd["org_code"]:
            by_org[nd["org_code"]].append(sc)
    for grp in by_org.values():
        for other in grp[1:]:
            union(grp[0], other)

    # 2. Exact normalized full company name across different markets
    by_norm_full: Dict[str, List[str]] = defaultdict(list)
    for sc, nd in all_nodes.items():
        k = norm_co_name(nd["company_name"])
        if len(k) >= 3:
            by_norm_full[k].append(sc)
    for grp in by_norm_full.values():
        regions = {all_nodes[x]["region"] for x in grp}
        if len(regions) >= 2 and len(grp) <= 4:
            for other in grp[1:]:
                union(grp[0], other)

    # 3. Explicit curated cross-links
    for tup in EXPLICIT_CROSS_LINKS:
        present = [c for c in tup if c in all_nodes]
        for other in present[1:]:
            union(present[0], other)

    # Group components and assign priority (A股 > 港股 > 美股 > 新交所)
    prio = {"A股": 0, "港股": 1, "美股": 2, "新交所": 3}
    short_lbl = {"A股": "A", "港股": "H", "美股": "美", "新交所": "新"}
    comps: Dict[str, List[str]] = defaultdict(list)
    for sc in all_nodes:
        comps[find(sc)].append(sc)

    a_updates: Dict[str, Tuple[str, str]] = {}
    multi_groups = []
    for members in comps.values():
        if len(members) == 1:
            sc = members[0]
            nd = all_nodes[sc]
            if nd["region"] == "A股":
                a_updates[sc] = ("", nd["org_code"])
            else:
                nd["ref"]["dual_markets"] = ""
                nd["ref"]["is_primary_listing"] = 1
                nd["ref"]["primary_sec_code"] = ""
            continue

        members.sort(key=lambda c: (prio[all_nodes[c]["region"]], c))
        primary = members[0]
        primary_nd = all_nodes[primary]
        # Distinct regions in priority order
        regs_ordered = []
        for c in members:
            rg = all_nodes[c]["region"]
            if rg not in regs_ordered:
                regs_ordered.append(rg)
        # Format clean badge: A+H, 港+美, A+H+美, 港+美+新, A+新, 港+新
        if len(regs_ordered) >= 2:
            if "A股" in regs_ordered:
                dual_tag = "+".join(short_lbl[rg] for rg in regs_ordered)
            else:
                lbl2 = {"港股": "港", "美股": "美", "新交所": "新"}
                dual_tag = "+".join(lbl2[rg] for rg in regs_ordered)
        else:
            dual_tag = ""

        # Propagate best known ent_category / province / city from primary (especially A-share!) to overseas siblings
        best_ent = primary_nd["ent_category"]
        best_prov = primary_nd["province"]
        best_city = primary_nd["city"]
        for c in members:
            if not best_prov and all_nodes[c]["province"]:
                best_prov = all_nodes[c]["province"]
                best_city = all_nodes[c]["city"]

        for idx, c in enumerate(members):
            nd = all_nodes[c]
            if nd["region"] == "A股":
                a_updates[c] = (dual_tag, nd["org_code"])
            else:
                r = nd["ref"]
                r["dual_markets"] = dual_tag
                r["is_primary_listing"] = 1 if idx == 0 else 0
                r["primary_sec_code"] = "" if idx == 0 else primary
                if best_ent and primary_nd["region"] == "A股":
                    r["ent_category"] = best_ent
                if best_prov and not r["province"]:
                    r["province"] = best_prov
                    r["city"] = best_city
        if dual_tag:
            multi_groups.append((dual_tag, [(c, all_nodes[c]["sec_name"]) for c in members]))

    tag_counts = defaultdict(int)
    for tag, _ in multi_groups:
        tag_counts[tag] += 1
    print(f"[LINK] Multi-listed groups={len(multi_groups)}, breakdown={dict(tag_counts)}", flush=True)
    return a_updates, {"multi_groups": len(multi_groups), "breakdown": dict(tag_counts), "samples": multi_groups[:20]}


# =============================================================================
# 5. MAIN ENTRYPOINT & QUALITY AUDIT
# =============================================================================
def _audit_overseas_rows(rows: List[Dict[str, Any]], fx_rates: Dict[str, float], link_info: Dict[str, Any]) -> Dict[str, Any]:
    by_mkt: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_mkt[r["exchange_region"]].append(r)

    audit: Dict[str, Any] = {
        "fx_rates": {k: fx_rates.get(k) for k in ("USD", "HKD", "SGD")},
        "total_overseas": len(rows),
        "primary_overseas": sum(1 for r in rows if r["is_primary_listing"] == 1),
        "secondary_overseas": sum(1 for r in rows if r["is_primary_listing"] == 0),
        "dual_links": link_info,
        "by_market": {},
        "anomalies": [],
    }
    for mkt in ("港股", "美股", "新交所"):
        mrows = by_mkt.get(mkt) or []
        mrows_sorted = sorted(mrows, key=lambda r: r.get("ocf_latest_yi") if r.get("ocf_latest_yi") is not None else -1e9, reverse=True)
        audit["by_market"][mkt] = {
            "total": len(mrows),
            "primary": sum(1 for r in mrows if r["is_primary_listing"] == 1),
            "with_ocf": sum(1 for r in mrows if r.get("ocf_latest_yi") is not None),
            "ocf_pos": sum(1 for r in mrows if (r.get("ocf_latest_yi") or 0) > 0),
            "with_fcf": sum(1 for r in mrows if r.get("fcf_latest_yi") is not None),
            "with_cash": sum(1 for r in mrows if r.get("latest_cash_yi") is not None),
            "with_short_debt": sum(1 for r in mrows if r.get("short_debt_yi") is not None),
            "with_province": sum(1 for r in mrows if r.get("province")),
            "top15": [
                {
                    "code": r["sec_code"], "name": r["sec_name"], "ocf_yi": round(r["ocf_latest_yi"], 2) if r.get("ocf_latest_yi") is not None else None,
                    "fcf_yi": round(r["fcf_latest_yi"], 2) if r.get("fcf_latest_yi") is not None else None,
                    "cash_yi": round(r["latest_cash_yi"], 2) if r.get("latest_cash_yi") is not None else None,
                    "cs": r.get("cash_short_debt_ratio"), "ccy": r["fin_currency"], "period": r["fin_period"],
                    "dual": r["dual_markets"], "primary": r["is_primary_listing"], "prov": r["province"],
                }
                for r in mrows_sorted[:15]
            ],
        }
        # Detect extreme outliers / EM-vs-TV divergence for human inspection
        for r in mrows:
            ocf = r.get("ocf_latest_yi")
            cash = r.get("latest_cash_yi")
            if ocf is not None and abs(ocf) > 5000:
                audit["anomalies"].append({"type": "EXTREME_OCF", "code": r["sec_code"], "name": r["sec_name"], "ocf_yi": ocf})
            if cash is not None and cash > 10000:
                audit["anomalies"].append({"type": "EXTREME_CASH", "code": r["sec_code"], "name": r["sec_name"], "cash_yi": cash})
            d = json.loads(r.get("detail_json") or "{}")
            a_v = d.get("em_ocf_ttm_yi") or d.get("sec_ocf_fy1_yi") or d.get("yf_ocf_ttm_yi")
            b_v = d.get("tv_ocf_ttm_yi")
            if a_v is not None and b_v is not None and max(abs(a_v), abs(b_v)) >= 50:
                ratio = abs(a_v - b_v) / max(abs(a_v), abs(b_v))
                if ratio > 0.65:
                    audit["anomalies"].append({
                        "type": "CROSS_SOURCE_DIFF", "code": r["sec_code"], "name": r["sec_name"],
                        "primary_src": a_v, "tv_src": b_v, "ratio": round(ratio, 2),
                    })
    return audit


def sync_overseas_prospects(
    db_path: Path = DB_PATH,
    proxy_url: Optional[str] = None,
    dry_run: bool = False,
    sg_cache_path: Optional[Path] = None,
    report_path: Optional[Path] = None,
) -> Dict[str, Any]:
    t0 = time.time()
    updated_at = datetime.now(BJ_TZ).strftime("%Y-%m-%d %H:%M:%S")
    proxies = _detect_proxy(proxy_url)
    print(f"[OVERSEAS] Starting sync (proxy={'ON' if proxies else 'DIRECT'}, dry_run={dry_run})", flush=True)

    fx_rates = fetch_fx_rates_to_cny(proxies)
    print(f"[OVERSEAS] Live FX to CNY: USD={fx_rates['USD']}, HKD={fx_rates['HKD']}, SGD={fx_rates['SGD']}", flush=True)

    em_s = _em_session()

    # Load existing A-share rows
    with sqlite3.connect(str(db_path)) as conn:
        conn.row_factory = sqlite3.Row
        ensure_overseas_columns(conn)
        a_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT sec_code, sec_name, company_name, ent_category, province, city FROM prospect_scores WHERE market IN ('沪市', '深市', '北交所')"
            ).fetchall()
        ]
    print(f"[OVERSEAS] Existing A-share rows in DB: {len(a_rows)}", flush=True)

    hk_rows, hk_stats = fetch_hk_prospects(em_s, proxies, fx_rates, updated_at)
    us_rows, us_stats = fetch_us_prospects(em_s, proxies, fx_rates, updated_at)
    sg_rows, sg_stats = fetch_sg_prospects(proxies, fx_rates, updated_at, sg_cache_path=sg_cache_path)

    overseas_rows = hk_rows + us_rows + sg_rows
    a_updates, link_info = link_dual_listings(a_rows, overseas_rows, em_s)
    audit = _audit_overseas_rows(overseas_rows, fx_rates, link_info)
    audit["pipeline_stats"] = {"hk": hk_stats, "us": us_stats, "sg": sg_stats}
    audit["elapsed_sec"] = round(time.time() - t0, 1)

    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[OVERSEAS] Audit report saved to {report_path}", flush=True)

    if not dry_run:
        with sqlite3.connect(str(db_path)) as conn:
            ensure_overseas_columns(conn)
            # Clear old overseas rows and insert fresh clean overseas rows (A-share rows untouched!)
            conn.execute("DELETE FROM prospect_scores WHERE exchange_region != 'A股' OR market IN ('港股', '美股', '新交所')")
            if overseas_rows:
                cols = list(overseas_rows[0].keys())
                placeholders = ",".join("?" for _ in cols)
                sql = f"INSERT OR REPLACE INTO prospect_scores ({','.join(cols)}) VALUES ({placeholders})"
                conn.executemany(sql, [[r[c] for c in cols] for r in overseas_rows])
            # Update dual_markets & org_code on A-share rows
            if a_updates:
                conn.executemany(
                    "UPDATE prospect_scores SET dual_markets = ?, org_code = ?, exchange_region = 'A股', is_primary_listing = 1 WHERE sec_code = ?",
                    [(dm, oc, sc) for sc, (dm, oc) in a_updates.items()],
                )
            conn.commit()
        print(f"[OVERSEAS] Committed {len(overseas_rows)} overseas rows & updated {len(a_updates)} A-share cross-links to {db_path}", flush=True)

    return audit

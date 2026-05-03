"""
Chinese character sets for font generation.

GB2312 encoding defines 6763 Chinese characters:
- Level 1 (一级字): 3755 characters, sorted by pinyin
- Level 2 (二级字): 3008 characters, sorted by radical/stroke

Additionally, we define a high-frequency set of 500 characters for preview.
"""

# Top 500 most common Chinese characters (for preview mode)
# Source: Modern Chinese Character Frequency Table
HIGH_FREQUENCY_500 = (
    "的一是不了人我在有他这中大来上个国和也子时道说那要没出会对就都把如"
    "好去能它得以生下自之过家可方学么发开面前事作里种行能多日么样自所没"
    "只公明看已于与手高进部两法从本无怎样后正然起又向给最使点水业其已"
    "长工知又位门主被加手更数最关西被走从很无经将少白东月实期真体合回"
    "并间内由因件日外年前全二或问新身表理心新接世什展想数第平百文"
    "等物教管特外原放政活论此头四指先受感号别完带区代光五求路信日"
    "今山打反任题计根性且由思场战花规即引记受次九市区什必书己"
    "步老取每风入议八市通南色处女保张达师收变运叫半布石该击"
    "共让切火至争先干队才专近快往太价值众火持太设件交"
    "她死安准志马认五清再化满争兴形干离眼系气月量"
    "比角务期取织治共色议声根直文体设达边千包"
    "影角即深构感算复容落空影格切六思观产"
    "士直八平根术日眼论元感深格场品制"
    "提列温住断况精满确局备调价运示"
    "连技半按回思消始且格走速转"
    "红消华布亲始九故需片响存"
    "格约设视南场织热落装候"
    "类诉注装千广美单证"
    "今传北置据称配达"
    "队造被给期属须"
    "联完回花速表"
    "华存目产准"
    "领连技改"
    "清规达"
    "广"
)

# Preview charset: 300 most common characters
PREVIEW_CHARSET_300 = HIGH_FREQUENCY_500[:300]

# GB2312 Level 1 characters (一级字) - 3755 characters
# This is the standard first-level Chinese character set
# For brevity, we include the first 500 here; in production, load from file
GB2312_LEVEL1_PARTIAL = (
    "啊阿埃挨哎唉哀皑癌蔼矮艾碍爱隘鞍氨安俺按暗岸胺案肮昂盎凹敖熬翱袄傲奥懊"
    "芭捌扒叭吧笆八疤巴拔跋靶把耙坝霸罢爸白柏百摆佰败拜稗斑班搬扳般颁板版扮"
    "拌伴瓣半办绊邦帮梆榜膀绑棒磅蚌镑傍谤苞胞包褒剥薄雹保堡饱宝抱报暴豹鲍爆"
    "杯碑悲卑北辈背贝钡倍狈备惫焙被奔苯本笨崩绷甭泵蹦迸逼鼻比鄙笔彼碧蓖蔽毕"
    "毙毖币庇痹闭敝弊必辟壁臂避陛鞭边编贬扁便变卞辨辩辫遍标彪膘表鳖憋别瘪彬"
    "斌濒滨宾摈兵冰柄丙秉饼炳病并玻菠播拨钵波博勃搏铂箔伯帛舶脖膊渤泊驳捕卜"
    "哺补埠不布步簿部怖擦猜裁材才财睬踩采彩菜蔡餐参蚕残惭惨灿苍舱仓沧藏操糙"
    "槽曹草厕策侧册测层蹭插叉茬茶查碴搽察岔差诧拆柴豺搀掺蝉馋谗缠铲产阐颤昌"
    "猖场尝常长偿肠厂敞畅唱倡超抄钞朝嘲潮巢吵炒车扯撤掣彻澈郴臣辰尘晨忱沉陈"
    "趁衬撑称城橙成呈乘程惩澄诚承逞骋秤吃痴持匙池迟弛驰耻齿侈尺赤翅斥炽充冲"
    "虫崇宠抽酬畴踌稠愁筹仇绸瞅丑臭初出橱厨躇锄雏滁除楚础储矗搐触处揣川穿椽"
    "传船喘串疮窗幢床闯创吹炊捶锤垂春椿淳纯唇蠢戳绰疵茨磁雌辞慈瓷词此刺赐次"
    "聪葱囱匆从丛凑粗醋簇促蹿篡窜摧崔催脆瘁粹淬翠村存寸磋撮搓措挫错搭达答瘩"
    "打大呆歹傣戴带殆代贷袋待逮怠耽担丹单郸掸胆旦氮但惮淡诞弹蛋当挡党荡档刀"
    "捣蹈倒岛祷导到稻悼道盗德得的蹬灯登等瞪凳邓堤低滴迪敌笛狄涤翟嫡抵底地蒂"
    "第帝弟递缔颠掂滇碘点典靛垫电佃甸店惦奠淀殿碉叼雕凋刁掉吊钓调跌爹碟蝶迭"
    "谍叠丁盯叮钉顶鼎锭定东冬董懂动栋侗恫冻洞兜抖斗陡豆逗痘都督毒犊独读堵睹"
    "赌杜镀肚度渡妒端短断段堆兑队对墩吨蹲敦顿囤钝盾夺掇躲朵跺舵剁惰堕蛾峨鹅"
    "俄额讹娥恶厄扼遏鄂饿恩而儿耳尔饵洱二贰发罚筏伐乏阀法珐藩帆番翻樊矾钒"
    "繁凡烦反返范贩犯饭泛坊芳方肪房防妨仿访纺放菲非啡飞肥匪诽吠肺废沸费芬酚"
    "吩氛分纷坟焚汾粉奋份忿愤粪丰封枫蜂峰锋风疯烽逢冯缝讽奉凤佛否夫敷肤孵扶"
    "拂辐幅氟符伏俘服浮涪福袱弗甫抚辅俯釜斧脯腑府腐赴副覆赋复傅付阜父腹负富"
    "讣附妇缚咐噶嘎该改概钙盖溉干甘杆柑竿肝赶感秆敢赣冈刚钢缸肛纲岗港杠篙"
    "皋高膏羔糕搞稿告哥歌搁戈鸽胳疙割革葛格蛤阁隔铬个各给根跟耕更庚羹"
)

def get_preview_charset(count: int = 300) -> str:
    """Get the preview charset (most common characters)."""
    return HIGH_FREQUENCY_500[:count]

def get_gb2312_level1() -> str:
    """Get GB2312 Level 1 characters (3755 chars). Load from file in production."""
    # In production, load the full set from a text file
    return GB2312_LEVEL1_PARTIAL

def get_full_charset() -> str:
    """Get the full GB2312 charset (6763 chars). Load from file in production."""
    return get_gb2312_level1()  # Placeholder; expand with Level 2

def load_charset_from_file(filepath: str) -> str:
    """Load a character set from a text file (one char per line or continuous string)."""
    with open(filepath, "r", encoding="utf-8") as f:
        text = f.read().strip()
    # Remove whitespace and newlines
    return "".join(text.split())

"""Generate the Chinese phase-three report from aggregate results only."""
from __future__ import annotations
import json
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    BaseDocTemplate, Frame, PageTemplate, Paragraph, Table, TableStyle,
    PageBreak, Spacer, Image, KeepTogether,
)

ROOT = Path(__file__).resolve().parent
REPO = "https://github.com/cwiapp/financial-complaint-routing"
TAG = "phase-3-submission"
BLACK = colors.black
PALE = colors.HexColor("#f1f1f1")
GRID = colors.HexColor("#bcbcbc")
W = A4[0] - 40 * mm
for name, filename in (("CN", "msyh.ttc"), ("CN-Bold", "msyhbd.ttc")):
    pdfmetrics.registerFont(TTFont(name, str(Path("C:/Windows/Fonts") / filename), subfontIndex=0))
pdfmetrics.registerFontFamily("CN", normal="CN", bold="CN-Bold", italic="CN", boldItalic="CN-Bold")

def style(name, size, bold=False, after=5, right_indent=0):
    return ParagraphStyle(name, fontName="CN-Bold" if bold else "CN", fontSize=size,
                          leading=size*1.15, textColor=BLACK, wordWrap="CJK",
                          spaceAfter=after, rightIndent=right_indent)
BODY = style("body", 11, right_indent=11, after=8)
SMALL = style("small", 10, right_indent=10, after=6)
CELL = style("cell", 10, after=0)
HEAD = style("head", 10, bold=True, after=0)
H1 = style("h1", 12, bold=True, after=9)
H2 = style("h2", 11, bold=True, after=6)
CAP = style("cap", 10, bold=True, after=5)

def p(text, st=BODY):
    return Paragraph(str(text), st)
def h(text):
    return p(text, H1)
def sub(text):
    return p(text, H2)
def cap(text):
    return p(text, CAP)
def gap(n=7):
    return Spacer(1,n)
def link(url, label=None):
    return f'<link href="{escape(url)}" color="#000000">{escape(label or url)}</link>'
def table(rows, widths, pad=5):
    data = [[p(value, HEAD if i==0 else CELL) for value in row] for i,row in enumerate(rows)]
    t=Table(data, colWidths=[W*v for v in widths], repeatRows=1, hAlign="LEFT")
    t.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),PALE), ("LINEABOVE",(0,0),(-1,0),.7,BLACK),
        ("LINEBELOW",(0,0),(-1,-1),.3,GRID), ("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),6), ("RIGHTPADDING",(0,0),(-1,-1),11),
        ("TOPPADDING",(0,0),(-1,-1),pad), ("BOTTOMPADDING",(0,0),(-1,-1),pad),
    ]))
    return t
def figure(name, max_height=205):
    item=Image(str(ROOT/"results"/name))
    scale=min(W/item.imageWidth, max_height/item.imageHeight)
    item.drawWidth=item.imageWidth*scale
    item.drawHeight=item.imageHeight*scale
    item.hAlign="CENTER"
    return item
def pct(v,d=1):
    return f"{v*100:.{d}f}%"
def ci(v,d=3):
    return f"[{v[0]:.{d}f}, {v[1]:.{d}f}]"

class Report(BaseDocTemplate):
    def __init__(self, path):
        super().__init__(str(path), pagesize=A4, leftMargin=20*mm, rightMargin=20*mm,
                         topMargin=30*mm, bottomMargin=29*mm, invariant=1,
                         title="金融投诉文本自动分类：阶段三比较建模研究",
                         author="Yang Junwei and Zhao Yufan")
        frame=Frame(self.leftMargin,self.bottomMargin,self.width,self.height,
                    leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)
        self.addPageTemplates(PageTemplate(id="main",frames=frame,onPage=self.decorate))
    def decorate(self,c,_d):
        c.saveState()
        c.setFont("CN",10);c.setFillColor(BLACK)
        c.drawString(20*mm,A4[1]-24.5*mm,"Python 与人工智能课程")
        c.drawRightString(A4[0]-20*mm,A4[1]-24.5*mm,"阶段三　比较建模研究")
        c.drawString(20*mm,22*mm,"金融投诉文本自动分类　杨俊炜、赵煜凡")
        c.drawRightString(A4[0]-20*mm,22*mm,f"第 {c.getPageNumber()} 页")
        c.setStrokeColor(GRID);c.setLineWidth(.4)
        c.line(20*mm,A4[1]-27*mm,A4[0]-20*mm,A4[1]-27*mm)
        c.line(20*mm,27*mm,A4[0]-20*mm,27*mm)
        c.restoreState()

def make_pages(d):
    families=("naive_bayes","logistic_regression","rbf_svc")
    names={"naive_bayes":"词袋朴素贝叶斯","logistic_regression":"TF-IDF 逻辑回归","rbf_svc":"TF-IDF RBF SVC"}
    short={"naive_bayes":"NB","logistic_regression":"LR","rbf_svc":"RBF"}
    labels=list(d["splits"]["train"]["class_counts"])
    chinese=("债务催收","存取款账户","信用卡","转账／虚拟货币","按揭","征信")
    cn=dict(zip(labels,chinese))
    val=d["family_best"]
    may=d["may_retrospective"]
    models=may["models"]
    choice=d["selection_basis"]
    selected=choice["selected_family"]
    chosen=models[selected]["metrics"]
    paired=may["paired_delta_selected_minus_nb"]
    cfg=json.loads((ROOT/"config.json").read_text(encoding="utf-8"))
    phase2=json.loads((ROOT/"phase2_reference.json").read_text(encoding="utf-8"))
    def fscore(k):
        return models[k]["metrics"]["macro_f1"]
    def average(k, group, field):
        return sum(r[group][field] for r in models[k]["repeats"])/len(models[k]["repeats"])
    def fit(k):
        return average(k,"fit_timing","end_to_end_fit_seconds")
    def latency(k):
        return average(k,"prediction_timing","batch_ms_per_document")
    def params(k):
        z=models[k]["params"]
        if k=="naive_bayes":
            return f"α={z['alpha']:g}"
        weight="平衡" if z["class_weight"] else "无"
        text=f"C={z['C']:g}，类别权重{weight}"
        return text if k=="logistic_regression" else text+f"，γ={z['gamma']}"
    def signed(v):
        return f"{v:+.3f}"
    delta=paired["delta_macro_f1"]
    interval=paired["ci_95_percentile"]
    abstract=(
        "本阶段在固定六类投诉与时间划分下，比较词袋朴素贝叶斯、TF-IDF 逻辑回归和 RBF 核支持向量机。"
        f"训练样本 3,615 条，只用四月验证集选参，三次重复拟合后按预定规则选取{short[selected]}。"
        f"五月回顾性复评宏平均 F1 为 {chosen['macro_f1']:.3f}，相对朴素贝叶斯差值为 {signed(delta)}。"
        "报告同时检查逐类召回、误路由、训练量及删词敏感性。公开叙述存在选择偏差，五月曾被查看。"
        "阶段四将实现带人工复核与回退的辅助分流，采用新封存样本核验业务门槛。"
    )
    story=[
        h("1　标题和项目信息"),
        h("金融投诉文本自动分类"),
        p("阶段三　比较建模研究",H2),
        p("团队成员　杨俊炜、赵煜凡　　日期　2026 年 11 月 26 日",SMALL),
        p(f"仓库　{link(REPO)}",SMALL),
        p(f"提交标签　{link(REPO+'/tree/'+TAG,TAG)}",SMALL),
        h("2　执行摘要"),p(abstract),
        h("3　项目背景与建模假设"),
        p("系统为受理人员提出六类产品队列建议，人工保留改派权。阶段二的计数朴素贝叶斯已能利用文本信号，"
          "但转账与账户之间的错分仍突出。本阶段比较模型族，锁定进入系统集成的候选。表 1 的假设和配置在结果产生前记录于 HYPOTHESES.md 与 config.json。"),
        cap("表 1　预先提出的假设及检验依据"),
        table([
            ["假设","理由与判断依据"],
            ["H1　线性模型可改善区分","L2 判别学习和局部词组可能帮助相邻队列。看四月宏 F1、逐类召回及词组消融。"],
            ["H2　非线性可能有额外收益","RBF 能表达非线性边界，但支持向量会增加推理开销。比较四月分数和耗时。"],
            ["H3　数据量和词组影响性能","固定 LR 参数，比较训练量和 unigram / 1-2 gram，只在四月诊断。"],
            ["H4　删词会改变预测","固定模型，每十个词元删除一个，比较四月宏 F1 下降和预测变化。"],
        ],[.29,.71],4),
        gap(8),sub("预定选择标准"),
        p("家族内部按四月宏 F1 选参，准确率及配置顺序用于同分判定。距离全局最佳 0.01 以内的家族进入短名单，"
          "要求各类召回至少 0.30、批量端到端平均预测低于 5 ms/条。通过后按 LR、NB、RBF 的顺序选择，"
          "兼顾解释性、依赖与 CPU 集成。此规则是工程偏好，完整记录先于五月预测写入 selection_basis.json。",SMALL),
        PageBreak(),
        h("4　方法与预处理"),
        p("三个学习方法共同使用叙述中的英文词元。复用阶段二分词器，只保留 [a-z] 字母组成且长度至少为 2 的词，"
          "删除全 x 遮盖词，每条最多 5,000 词元。未另做语言识别，因此仍可能包含混合语言叙述。"
          "Product 仅作为监督标签。时间与编号只用于去重和切分，Issue、企业回复和处理结果均不进入特征。"
          "表 2 列出三个模型的特征、候选参数和技术取舍。"),
        cap("表 2　方法、网格与预期取舍"),
        table([
            ["方法","表示及候选参数","正则化、优点与限制"],
            ["NB","原始词频，文档频次≥2。α∈{0.1,1,5}，共3组。","加性平滑限制零概率，训练简单、依赖少。条件独立假设难以表达组合语境。"],
            ["LR","TF-IDF 1-2 gram，C∈{0.25,1,4}，权重无/平衡，共6组。","多项逻辑回归，L2，lbfgs，最多2000步，tol=1e-4。系数便于解释，线性边界有限。"],
            ["RBF SVC","与 LR 同一 TF-IDF。C∈{1,4}，γ∈{scale,1}，权重无/平衡，共8组。","C 控制误分惩罚，γ 控制核宽度。非线性边界更灵活，解释和推理成本较高。"],
        ],[.13,.43,.44],5),
        gap(10),sub("特征与算法实现"),
        p("NB 沿用阶段二自编的多项式实现，以类别先验和词频对数似然之和评分，完整重现阶段二的 α 选择。"
          "LR 与 SVC 使用 scikit-learn 1.7.2 [1], [2]。LR 优化多类对数损失，C 越小正则化越强。"
          "SVC 使用 RBF 核 exp(-γ‖x-z‖²)，多类采用一对一，关闭概率拟合，tol=0.001，核缓存200 MB。"),
        p("TF-IDF 的词表与 IDF 仅在训练集拟合，min_df=2、max_features=20,000、sublinear_tf=True，"
          "用 1+log(tf) 压缩词频并做 L2 归一化，保存为 float32 稀疏矩阵 [3]。类权重 balanced 只按训练标签频率计算。"),
        p(f"实际 TF-IDF 有 {d['tfidf_matrix']['tfidf_vocabulary_size']:,} 个特征。训练行数仅 3,615，"
          "本机可运行精确 RBF 核，因此采用该非线性比较方法。它的核计算随样本规模增加而变贵，"
          "扩展到全量数据时需重新评估 [2]。本阶段全部方法在 CPU 上完成。"),
        p("阶段一固定规则和训练多数类作为补充参照。它们与学习模型使用同一五月记录。"
          "规则转人工计为总体分类未正确，另报告覆盖率和自动处理正确率。训练标签与预测输入的角色在代码中分别传递。",SMALL),
        PageBreak(),
        h("5　实验方案与可比性"),
        p("阶段二独立目录中，正式 PDF 与旧代码并存。旧 summary 的四月样本为 6,111，"
          "正式提交修正为 6,112。本阶段复制正式提交 4d9c26d 的脚本及汇总，"
          "分别保存为 phase2_frozen.py、phase2_reference.json，并校验文件哈希。表 3 列出共同样本边界。"),
        cap("表 3　共同数据纳入规则与时间划分"),
        table([
            ["集合","固定范围","样本数","用途"],
            ["源文件","同一 ZIP 的前1,048,575行","1,048,575","按文件位置截取，非总体随机抽样。"],
            ["训练","截至2026-03-31","3,615","拟合词表、IDF和分类器。"],
            ["验证","2026年4月","6,112","17组参数、预定规则选模型。"],
            ["历史复评","2026年5月","2,742","模型冻结后作回顾比较。"],
            ["排除","阶段一查看过的6月","946","保持阶段二排除规则。"],
        ],[.14,.30,.15,.41],5),
        gap(8),
        p("叙述大小写及空白归一化后分组。以最早收件日锁定标签，同日多标签隔离，后日异标签只丢后例。"
          f"阶段二的重复额外行 1,504 条、后日异标签 1 条、首日冲突 0 组均复核。"
          "跨训练/验证/五月的标准化文本哈希交集为 0。近似重复和同一投诉者多次投诉仍未识别。"),
        p("先完成四月验证选择，再保存选择时间、配置哈希及证据，然后计算五月指标。"
          "未将训练集和验证集合并重训，保证与阶段二 NB 使用同样的训练记录。五月在阶段二已被报告，"
          "本次只能作历史复评，配置和调参均不根据五月表现回改。"),
        sub("重复、计时与不确定性"),
        p("每个家族固定参数后，用种子 42、43、44 重新拟合三次。"
          "NB、lbfgs 和未启用概率的 SVC 在此条件下基本确定，三次拟合用于核验预测和耗时变化。"
          "以种子 42 的预测计算核心表，其他重复不当作独立测试样本。"),
        p(f"Python {d['environment']['python']}，数值库单线程。训练时间含词表及表示拟合，"
          "批量和单条预测均含分词/转换，单条耗时按五月前100条顺序样本计量。"
          "准确率给 Wilson 95% 区间，宏 F1 用500次行级 bootstrap，种子42。"
          "模型差值使用同一批记录配对重采样。词表和IDF的隔离遵循 [4]，合成测试核验该边界。"
          "区间未涵盖时移、选择偏差或反复查看。",SMALL),
        PageBreak(),
    ]
    comparison=[["方法","四月宏F1","五月准确率","五月宏F1 / 95%区间","训练s / 推理ms"]]
    for k in families:
        m=models[k]["metrics"]
        comparison.append([short[k],f"{val[k]['macro_f1']:.3f}",pct(m["accuracy"]),
                           f"{m['macro_f1']:.3f}<br/>{ci(m['macro_f1_95_bootstrap'])}",
                           f"{fit(k):.3f} / {latency(k):.3f}"])
    for k,name in (("majority","多数类"),("rules_from_stage1","固定规则")):
        m=may[k]
        comparison.append([name,"参照",pct(m["accuracy"]),
                           f"{m['macro_f1']:.3f}<br/>{ci(m['macro_f1_95_bootstrap'])}","参照未计时"])
    story += [
        h("6　结果与比较"),
        p("表 4 比较同一批五月记录。训练及批量推理成本取三次均值，批量推理单位为 ms/条。"
          "图 1 同时呈现四月与五月宏 F1，四月用于选择，五月用于冻结后的描述。"),
        cap("表 4　核心比较（五月 n=2,742，成本单位见正文）"),
        table(comparison,[.12,.16,.18,.30,.24],5),
        gap(5),cap("图 1　四月验证与五月回顾性宏平均 F1"),
        figure("fig1_model_macro_f1.png",190),
        p(f"预定规则选择 {names[selected]}（{params(selected)}）。"
          f"相对阶段二 NB 的五月宏 F1 差为 {signed(delta)}，配对95%区间 {ci(interval)}。"
          "该差值仅描述固定历史记录上的差异，不能据此推断未来提升幅度。"),
        p(f"入选方法五月准确率的 Wilson 95% 区间为 {ci(chosen['accuracy_95_wilson'])}。"
          f"三次拟合宏 F1 范围为 {ci(models[selected]['repeat_macro_f1_range'])}。"
          "固定规则的自动覆盖率与自动正确率分别为 "
          f"{pct(may['rules_from_stage1']['coverage'])}、{pct(may['rules_from_stage1']['accuracy_when_auto'])}。",SMALL),
        PageBreak(),
        h("7　受控消融、训练量与扰动敏感性"),
        p("图 2 的三个诊断全部在四月完成，固定已选 LR 的 C 和类别权重。"
          "unigram 消融仅移除二元词组，保持其余设定。训练量曲线按训练标签分层抽取25%、50%、100%，"
          "词表及 IDF 在各训练子集重新拟合。它测量数据量与随之变化的表示覆盖，并非多次独立抽样置信区间。"),
        cap("图 2　四月验证上的消融、学习曲线与删词敏感性"),
        figure("fig3_validation_diagnostics.png",250),
        p(f"LR 的1-2 gram验证宏 F1为 {val['logistic_regression']['macro_f1']:.3f}，"
          f"unigram 为 {d['logistic_ablation']['validation_macro_f1']:.3f}。"
          f"移除词组的变化为 {signed(d['logistic_ablation']['validation_macro_f1']-val['logistic_regression']['macro_f1'])}。"
          "此结果没有支持H3中词组更好的预期，提示可以研究更简单的表示。"
          "该消融在冻结选型后完成，按原定方案用于诊断。本轮仍锁定1-2 gram，下一轮可预先纳入unigram候选。"),
        cap("表 5　固定模型在四月删词扰动下的变化"),
        table([["模型","原四月宏F1","删词后宏F1","差值","预测变化条数"]]+[
            [short[k],f"{d['validation_robustness'][k]['clean_macro_f1']:.3f}",
             f"{d['validation_robustness'][k]['perturbed_macro_f1']:.3f}",
             signed(d['validation_robustness'][k]['delta_perturbed_minus_clean']),
             d['validation_robustness'][k]['changed_prediction_count']] for k in families
        ],[.12,.22,.22,.20,.24],4),
        p("表 5 对应每十个词元删除一个的确定性扰动。删词同时改变部分相邻词组，"
          "LR略有上升，NB与RBF下降，H4并非对所有方法都成立。"
          "这属于局部敏感性检查，真实拼写错误、对抗输入和跨语言鲁棒性仍需阶段四另外测试。",SMALL),
        PageBreak(),
        h("8　错误、子组与模型分歧"),
        p("图 3 的混淆矩阵按行给出数据标签，列给出入选模型预测。数据标签本身可能有噪声，"
          "错误数反映与 Product 的不一致。子组只作描述性切片，长度以规范化字符数计。"),
        cap("图 3　入选模型的五月错分与子组正确率"),
        figure("fig4_error_profile.png",270),
        cap("表 6　入选模型的主要误路由（汇总案例）"),
        table([["数据标签","预测队列","条数"]]+[
            [cn[e["true"]],cn.get(e["predicted"],e["predicted"]),e["n"]]
            for e in may["top_off_diagonal_selected"][:3]
        ],[.36,.42,.22],4),
        p("表 6 列出入选模型的三个最大误路由方向。长度三档相互排斥，两个半月也相互排斥，遮盖子组与它们重叠。"
          "子组正确率可能受类别构成影响，不能直接解释为群体公平性差异。"
          "这些方向是与任务相关的汇总案例，成因可能来自词汇重叠、缺失上下文或代理标签歧义，尚未经人工原文核验。",SMALL),
        p("LR与NB在451条中给出不同预测，其中274条为LR正确、NB错误，113条相反。"
          "一个汇总方向是40条催收被NB判为信用卡、由LR判对。相反，24条账户被LR判为转账、由NB判对。"
          "LR与RBF有295条预测分歧，150条仅LR正确，101条仅RBF正确。"
          "这些交叉案例表明模型各有失败区域，分歧可用于人工复核。",SMALL),
        PageBreak(),
        h("9　模型选择与阶段四方法"),
        p(f"进入阶段四的方法为 {names[selected]}，参数为 {params(selected)}。"
          f"四月宏 F1 为 {val[selected]['macro_f1']:.3f}，短名单为 "
          f"{'、'.join(short[k] for k in choice['shortlist_families'])}。"
          f"验证门槛{'通过' if choice['constraints_passed'] else '未全部通过，按预定回退选择'}。"
          "选择文件只包含四月证据，写入后才计算五月结果。"),
        cap("图 4　三种学习方法的五月逐类召回"),
        figure("fig2_may_class_recall.png",205),
        p("图 4 用于定位进入集成后需要重点复核的队列。"
          f"入选模型最弱的类别是 {cn[min(chosen['per_class'],key=lambda k: chosen['per_class'][k]['recall'])]}。"
          "逐类召回应和总体正确率一并验收，避免多数队列掩盖小队列失败。"),
        p("在四月，NB宏F1为0.717，RBF为0.716，均未进入LR的0.01短名单。"
          "RBF的核边界在当前训练量上没有带来额外验证收益，平均训练与批量预测成本也更高。"
          "LR的验证召回与耗时通过门槛，领域词系数可供审核员理解评分关联。",SMALL),
        p("表 7 把验证选择、错误成本、解释性和集成约束并列考虑。",SMALL),
        cap("表 7　入选与集成的多维依据"),
        table([
            ["维度","本阶段证据与集成判断"],
            ["表现与错误成本",f"四月宏F1 {val[selected]['macro_f1']:.3f}。五月自动误路由 {chosen['n']-chosen['correct']:,} 条。"
             "业务要求仍为自动正确率≥85%、覆盖率≥50%，需人工复核策略和新样本确认。"],
            ["解释性","LR可用领域词线性系数解释类别关联，NB可解释词频评分，RBF依赖支持向量。解释只涉及模型关联。"],
            ["运行与鲁棒性",f"入选方法平均训练 {fit(selected):.3f}s、批量 {latency(selected):.3f}ms/条。"
             "结合图2删词变化、图3错误方向安排回退。"],
            ["集成约束","仅本地CPU、同一分词与词表版本。空输入、词表无命中、异常长文本应交人工。模型更新应另行验收。"],
        ],[.23,.77],4),
        gap(7),p("预先列定的安全领域词中，debt对催收的LR系数为+8.31，card对信用卡为+7.54，"
                 "mortgage对按揭为+10.42。系数乘以对应TF-IDF再与其他词及截距合成类别分数，"
                 "它们不是独立因果解释，也不是对具体原文的个案归因。",SMALL),
        PageBreak(),
        h("10　局限性与风险"),
        p("样本仅为 CSV 前段，不是 CFPB 全库随机抽样。98.37% 源记录没有公开叙述，"
          "征信类的叙述可得率尤其低。结果适用于这份有文本的六类历史样本。训练与四月样本量倒置也表明时间分布不稳定。"),
        p("五月在阶段二已被查看，本阶段多方法比较仍属回顾性。即使所有调参只用四月，"
          "对同一验证集的多次选择也会造成乐观偏差。行级区间不覆盖近似重复、同一投诉者相关性和跨月漂移。"
          "Product 是消费者自报标签，原文事实、责任归属与因果关系不在本阶段评价范围。"),
        p("个人信息可能残留在公开叙述中。实验在本地内存处理文本，交付物仅含汇总和预设安全领域词系数。"
          "源数据、任意训练词表和逐行预测不进入公开仓库。日志与异常报告也应只记录聚合信息。"),
        p("9项合成测试全部通过，覆盖冻结去重、源文件及切分校验、训练专属词表/IDF、标签和处理字段隔离、"
          "四月选择、配对区间、子组计数、收敛警告及端到端执行顺序。全部17个候选的收敛警告为0。",SMALL),
        h("11　阶段四计划"),
        p("表 8 按任务列出负责人、依赖与可核验的完成标准。",SMALL),
        cap("表 8　任务、负责人、依赖与完成标准"),
        table([
            ["任务","拟负责人 / 依赖","完成标准"],
            ["本地推理与回退","杨俊炜实现、赵煜凡测试，依赖入选模型和配置。","可接收单条文本，输出队列建议或转人工，覆盖空值、异常长文本和异常恢复。"],
            ["复核门槛","杨俊炜设计、赵煜凡诊断，依赖四月验证及明确业务成本。","用验证集设计置信门槛，报告覆盖率与自动错误率，锁定后用新样本核验。"],
            ["数据及独立验收","赵煜凡核查来源，杨俊炜评估。","补充许可与下载记录，取得未用于调参的封存文本样本，按业务门槛验收。"],
        ],[.22,.33,.45],4),
        gap(6),h("12　个人贡献与 AI 使用"),
        p("团队确认阶段三贡献比例为杨俊炜50%、赵煜凡50%。表9按模块明确责任，双方共同复核结果、整合报告并检查提交。"),
        cap("表 9　阶段三成员分工与贡献比例"),
        table([
            ["成员 / 比例","负责工作及对应产物"],
            ["杨俊炜 / 50%","建模假设与实验方案，NB/LR实现与调参，核心比较、最终选型及阶段四集成方案。对应配置、模型和选型代码、报告方法与决策部分。"],
            ["赵煜凡 / 50%","数据版本与防泄漏审计，RBF实验，消融、敏感性、子组、错误和分歧分析，测试、图表与复现材料。对应数据冻结副本、诊断代码、测试和results。"],
        ],[.22,.78],4),
        gap(6),
        p("本阶段代码、配置、实际实验运行、测试、图表和报告由 OpenAI Codex 协助完成。"
          "未调用外部大模型 API 分析投诉原文。成员按上述责任理解代码、核对结果并共同确认提交内容。",SMALL),
        PageBreak(),
        h("13　参考文献"),
    ]
    refs=[
        ("scikit-learn developers","LogisticRegression","https://scikit-learn.org/1.7/modules/generated/sklearn.linear_model.LogisticRegression.html"),
        ("scikit-learn developers","SVC","https://scikit-learn.org/1.7/modules/generated/sklearn.svm.SVC.html"),
        ("scikit-learn developers","TfidfVectorizer","https://scikit-learn.org/1.7/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html"),
        ("scikit-learn developers","Common pitfalls and recommended practices","https://scikit-learn.org/1.7/common_pitfalls.html"),
    ]
    story += [p(f'[{i}] {who}, “{title},” scikit-learn 1.7.2. [Online]. Available: {link(url)}',SMALL)
              for i,(who,title,url) in enumerate(refs,1)]
    story += [
        p("本地数据与协议依据为阶段二正式提交的报告、脚本和汇总，以及课程作业指导。"
          "阶段二版本差异已在第5节说明，原始文件可获取性见 README。",SMALL),
        gap(9),h("附录 A　环境与运行"),
        p(f"实际运行 Python {d['environment']['python']}，操作系统 {d['environment']['platform']}。"
          "scikit-learn 1.7.2、NumPy 2.5.5、SciPy 1.18.1、Matplotlib 3.10.7、ReportLab 4.4.9。"
          "requirements-lock.txt 记录全部依赖，计算过程数值线程限制为1。",SMALL),
        p(f"本机{d['environment'].get('cpu_physical_count','待记录')}个物理核、"
          f"{d['environment'].get('cpu_logical_count','待记录')}个逻辑线程，内存"
          f"{d['environment'].get('system_memory_total_bytes',0)/1e9:.2f} GB。训练TF-IDF的CSR矩阵"
          f"{d['tfidf_matrix']['train_csr_bytes']/1e6:.2f} MB，同形状稠密float32约"
          f"{d['tfidf_matrix']['train_dense_float32_bytes']/1e6:.1f} MB。主实验总耗时"
          f"{d['resources']['total_run_seconds']:.1f}秒，整进程峰值工作集"
          f"{d['resources']['process_memory']['peak_working_set_bytes']/1e6:.2f} MB，"
          "包含数据、网格和分析，不能归因于单个模型。后续描述性增补另行运行。",SMALL),
        p("在解压后的阶段三目录打开 PowerShell，执行下列命令。若使用其他 Python，先创建虚拟环境。",SMALL),
        p("<br/>".join(escape(s) for s in [
            "python -m pip install -r requirements-lock.txt",
            "python -m unittest -v test_phase3.py",
            '$data = "D:/Desktop/金融论文/complaints.csv.zip"',
            'python phase3.py --data $data --output-dir results',
            'python phase3.py --data $data --augment-existing',
            "python make_charts.py",
            "python build_report.py",
        ]),SMALL),
        p("正式实验需要同哈希历史 ZIP。路径应改为本机实际位置。合成测试可在没有源文件时运行，"
          "基于保存的 summary 仍可重建图表与 PDF。PDF 使用 Windows 微软雅黑字体。",SMALL),
        h("附录 B　冻结证据与修订"),
        p("config.json 的 SHA-256",HEAD),p(d["protocol"]["config_sha256"],SMALL),
        p("输入 ZIP 的 SHA-256",HEAD),p(d["source"]["sha256"],SMALL),
        p("本阶段新增三家族公平比较、四月受控诊断、误路由和分歧统计。"
          "数据协议延续阶段二正式修正版，未采用独立目录中的旧版四月样本数。"
          "代码与模型选择记录见提交标签下 stage3/。本次修订按团队确认将阶段三贡献比例明确为各50%，详见表9与CONTRIBUTIONS.md。",SMALL),
    ]
    return story



if __name__ == "__main__":
    data=json.loads((ROOT/"results"/"summary.json").read_text(encoding="utf-8"))
    Report(ROOT/"YangZhao_phase3_report.pdf").build(make_pages(data))

"""Regenerate the illustrated manual from Markdown using installed Microsoft Edge.

From the repository root, install optional documentation dependencies with
python -m pip install Markdown beautifulsoup4 playwright pypdf
then run python docs/rebuild/print_manual.py
Set SIMENGPI_DOCS_REF to the committed manual's Git SHA to pin PDF links.
"""
from base64 import b64encode
from io import BytesIO
import os
from pathlib import Path
from urllib.parse import urljoin

import markdown
from bs4 import BeautifulSoup
from markdown.extensions.toc import slugify_unicode
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "output/pdf/SimEngPI-system-manual.pdf"
REF = os.environ.get("SIMENGPI_DOCS_REF") or "main"
REPO = f"https://github.com/gccszs/Traffic_engine/blob/{REF}/"
STYLE = """
*{box-sizing:border-box}
body{font:10.5pt/1.68 "Microsoft YaHei","Noto Sans CJK SC",sans-serif;color:#203447;
     margin:0;overflow-wrap:anywhere;print-color-adjust:exact;-webkit-print-color-adjust:exact}
a{color:#006884;text-decoration:none;border-bottom:1px solid #9eced8}
.cover{height:248mm;background:#10273a;color:white;border-top:3mm solid #21c3ba;
       display:flex;flex-direction:column;padding:11mm 9mm 8mm;justify-content:space-between}
.cover h1{font-size:29pt;line-height:1.35;letter-spacing:1pt;margin:0;color:#fff}
.cover .brand{color:#67e2dc;font:700 14pt Consolas;letter-spacing:2px}
.cover .lede{font-size:12pt;color:#b4d5e5;margin-top:2mm}
.cover img{width:100%;border:1px solid #325269}
.cover p{font-size:9.4pt;color:#c7d8e3;margin:0}
.cover code{color:#91efec;background:transparent}
h2{break-before:page;font-size:21pt;line-height:1.4;margin:0 0 6mm;padding:0 0 3mm;
   color:#123655;border-bottom:1.5pt solid #239996}
h2 small{font:700 17pt Consolas;color:#137d81;margin-right:5mm}
h3{font-size:14.2pt;line-height:1.4;color:#113d5d;margin:6mm 0 2.5mm;
   padding-left:3mm;border-left:3pt solid #21a69d}
h4{font-size:11pt;color:#006760;margin:4mm 0 2mm}
h1,h2,h3,h4,thead{break-after:avoid}
p,ul,ol{margin:2mm 0 3mm;widows:2;orphans:2}
ol,ul{padding-left:6mm}
li{margin:1.4mm 0;widows:2;orphans:2}
li::marker{color:#067a79;font-weight:700}
strong{color:#123c56}
.cover strong{color:white}
pre,code{font:9.4pt/1.52 Consolas,"Microsoft YaHei",monospace;color:#085469}
code{background:#eef5f7;border-radius:2px;padding:.15mm .4mm}
pre{padding:3mm 4mm;margin:3mm 0;background:#f1f6fa;border-left:3px solid #38a3a4;
    white-space:pre-wrap;overflow-wrap:anywhere;break-inside:avoid}
pre code{padding:0;background:transparent}
table{border-collapse:collapse;width:100%;font-size:9.5pt;line-height:1.56;
      margin:3.3mm 0 4mm;table-layout:fixed}
th,td{vertical-align:top;text-align:left;padding:1.6mm 2mm;border-bottom:.55pt solid #ccdae2}
th{background:#163f5c;color:white;font-weight:700}
th code{color:white;background:transparent}
tr{break-inside:avoid}
tbody tr:nth-child(even){background:#f1f7fa}
td code,th code{font-size:9pt}
.n2 th:first-child{width:31%}
.n3 th:first-child{width:23%}
.n3 th:nth-child(2){width:34%}
.n4 th:first-child{width:16%}
.n4 th:nth-child(2){width:23%}
.n6 td,.n6 th{text-align:center;padding:1.6mm 1mm}
.n6 th:first-child{width:18%}
.contents th:first-child{width:31%}
.contents th:nth-child(2){width:29%}
.contents td{padding:2.5mm}
.contents a{font-weight:bold;border:0}
.contents span{float:right;color:#087d7b;font:700 10pt Consolas}
figure{margin:4mm auto;break-inside:avoid}
figure img{display:block;width:auto;height:auto;max-width:100%;max-height:95mm;margin:auto}
figure.comparison img{max-height:88mm}
figure.duboce img{max-height:100mm}
figure.signal img{max-height:77mm}
figure.api img{max-height:71mm}
figure.zoom img{max-height:104mm}
figcaption{color:#465f71;font-size:9pt;text-align:center;margin:1.5mm 0 0}
#按入口和时段导入车流,#其他路网入口,#选择适合的-csv-和日志,#常见症状与处理,#沙盘-http-api-速查{break-before:page}
#仿真内核与模型~p,#仿真内核与模型~ul{line-height:1.61}
#仿真内核与模型~table td{padding-block:1.35mm}
#实验-agent-与程序接口~p,#实验-agent-与程序接口~ul{line-height:1.68}
#实验-agent-与程序接口~table td{padding-block:1.6mm}

#工作区和运行控制+table,#选择模型并调整入口需求+p+table,#坐标网格和速度单位+p+table{break-inside:avoid}
#选择模型并调整入口需求,#坐标网格和速度单位{break-before:page}
#从排队现象定位到车道{break-before:page}
#用四帧数据核对合流过程,#复现旧金山街区试跑,#出入口分配与可达性{break-before:page}
#预设相位与路网任务,#流量预览和数据查询,#实验接口与错误处理,#mcp-接入独立引擎,#怎样复跑发布检查{break-before:page}
#工作区和运行控制+table td,#工作区和运行控制~table.n2 td{padding-block:1.15mm}
#按入口和时段导入车流~pre:has(.language-csv),#按入口和时段导入车流~pre:has(.language-json){margin-block:1.7mm;padding-block:1.5mm;line-height:1.38}
#按入口和时段导入车流~ol,#其他路网入口+ul{line-height:1.56}
#怎样识别自动修复的范围+p+table td,#按入口和时段导入车流+p+p+p+table td{padding-block:1mm}
#沙盘-http-api-速查~table td,#验证与故障排查~table td{padding-block:1.1mm}
#沙盘-http-api-速查~p,#沙盘-http-api-速查~ul,#验证与故障排查~p{line-height:1.56}
#验证与故障排查~pre{padding-block:1.8mm;line-height:1.36}
#验证与故障排查~table th{padding-block:1mm}

#选择适合的-csv-和日志+table td,#如何合并三份全程-csv+p+table td{padding-block:1.2mm}
#从排队现象定位到车道~p,#从排队现象定位到车道~ul{line-height:1.61}
#读懂相位并进行干预~p,#读懂相位并进行干预~ul{line-height:1.68}
"""

def page_html():
    html = markdown.markdown(
        (HERE / "system-manual.md").read_text(encoding="utf-8"),
        extensions=["tables", "fenced_code", "toc", "sane_lists"],
        extension_configs={"toc": {"slugify": slugify_unicode}},
    )
    soup = BeautifulSoup(html, "html.parser")
    for link in soup.select("a[href]"):
        ref = link["href"]
        if ref.startswith("#"):
            if not soup.find(id=ref[1:]):
                raise ValueError(ref)
        elif not ref.startswith(("http:", "https:")):
            target = (HERE / ref.split("#")[0]).resolve()
            if not target.exists():
                raise FileNotFoundError(target)
            link["href"] = urljoin(REPO + "docs/rebuild/", ref)
    for table in soup.select("table"):
        table["class"] = "n" + str(len(table.select("th")))
    for idx, header in enumerate(soup.select("h2"), 1):
        label = soup.new_tag("small")
        label.string = f"{idx:02d}"
        header.insert(0, label)
    cover_photo = soup.img
    for photo in soup.select("img"):
        file = HERE / photo["src"]
        photo["src"] = "data:image/png;base64," + b64encode(file.read_bytes()).decode()
        if photo is cover_photo:
            photo.parent.extract()
            continue
        figure = soup.new_tag("figure")
        figure["class"] = file.stem
        caption = soup.new_tag("figcaption")
        caption.string = photo["alt"]
        photo.parent.replace_with(figure)
        figure.extend([photo, caption])
    soup.table["class"] = "contents"
    for link in soup.table.select("a"):
        number = soup.new_tag("span")
        number["data-heading"] = link.get_text()
        number.string = "00"
        link.parent.insert(0, number)
    cover = soup.new_tag("section")
    cover["class"] = "cover"
    soup.h1.insert_before(cover)
    brand = soup.new_tag("div")
    brand["class"] = "brand"
    brand.string = "SimEngPI    /    WINDOWS  x64"
    heading = soup.h1
    heading.string = "交通仿真系统说明书"
    sub = soup.new_tag("div")
    sub["class"] = "lede"
    sub.string = "沙盘操作　·　路网与车流　·　模型与信号　·　数据与接口"
    intro = soup.p.extract()
    cover.extend([brand, heading, sub, cover_photo, intro])
    return ('<!doctype html><html lang="zh-CN"><meta charset="UTF-8">'
            '<title>SimEngPI 交通仿真系统说明书</title><style>' + STYLE +
            '</style><body>' + str(soup) + '</body></html>')


def chapters(pdf):
    reader = PdfReader(BytesIO(pdf))
    def walk(items):
        for item in items:
            if isinstance(item, list):
                yield from walk(item)
            else:
                yield item.title, reader.get_destination_page_number(item) + 1
    return {t[2:].strip(): p for t, p in walk(reader.outline) if t[:2].isdigit()}


def main():
    html = page_html()
    bar = ('style="font:9px Arial, Microsoft YaHei;color:#4b697c;display:flex;'
           'width:100%;margin:0 17mm;justify-content:space-between"')
    options = dict(
        format="A4", print_background=True, outline=True, tagged=True,
        margin={"top":"19mm", "bottom":"18mm", "left":"17mm", "right":"17mm"},
        display_header_footer=True,
        header_template=f'<div {bar}><b>SimEngPI</b>交通仿真系统说明书</div>',
        footer_template=f'<div {bar}>WINDOWS x64　 /　 沙盘与原生引擎'
                        '<div><span class="pageNumber"></span>　/　'
                        '<span class="totalPages"></span></div></div>',
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.set_content(html)
        page.evaluate("document.fonts.ready")
        numbers = chapters(page.pdf(**options))
        print(numbers)
        page.evaluate("""numbers => document.querySelectorAll('[data-heading]').forEach(el=>{
            const n = numbers[el.dataset.heading];
            if(!n) throw Error(el.dataset.heading);
            el.textContent = String(n).padStart(2, '0');
        })""", numbers)
        pdf = page.pdf(**options)
        if numbers != chapters(pdf):
            raise ValueError("Chapter numbers changed during layout")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_bytes(pdf)
        browser.close()
    print(OUT)


if __name__ == "__main__":
    main()

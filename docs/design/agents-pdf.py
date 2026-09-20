import pathlib, re, sys
import markdown

src = pathlib.Path("/home/user/AI-E-Audit-Platform/docs/AGENTS.md").read_text()

# The title line becomes the cover heading; keep it out of the body flow twice.
body = markdown.markdown(
    src,
    extensions=["tables", "fenced_code", "toc", "sane_lists", "attr_list"],
)

CSS = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm; }
:root {
  --ink: #16191d; --muted: #5b6672; --rule: #d8dee6;
  --accent: #14556b; --chip: #eef3f6; --code: #f4f6f8;
}
* { box-sizing: border-box; }
body {
  font-family: "Source Serif 4", Georgia, "Times New Roman", serif;
  color: var(--ink); font-size: 10.3pt; line-height: 1.55; margin: 0;
  -webkit-print-color-adjust: exact; print-color-adjust: exact;
}
h1, h2, h3 {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  line-height: 1.25; color: var(--accent); font-weight: 650;
}
h1 { font-size: 21pt; margin: 0 0 4pt; letter-spacing: -0.2pt; }
h2 {
  font-size: 13.5pt; margin: 20pt 0 7pt; padding-top: 7pt;
  border-top: 1.4pt solid var(--rule); break-after: avoid;
}
h3 { font-size: 11pt; margin: 14pt 0 5pt; color: var(--ink); break-after: avoid; }
h2 + p, h3 + p, h2 + table, h3 + table { break-before: avoid; }
p { margin: 0 0 7pt; }
hr { display: none; }
a { color: var(--accent); text-decoration: none; }

table {
  width: 100%; border-collapse: collapse; margin: 8pt 0 12pt;
  font-size: 8.7pt; line-height: 1.4; break-inside: auto;
}
thead { display: table-header-group; }
tr { break-inside: avoid; }
th {
  text-align: left; background: var(--chip); color: var(--accent);
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size: 8.2pt; font-weight: 650; letter-spacing: 0.2pt;
  text-transform: uppercase; padding: 5pt 7pt;
  border-bottom: 1.2pt solid var(--rule);
}
td { padding: 5pt 7pt; border-bottom: 0.6pt solid var(--rule); vertical-align: top; }
td:first-child { white-space: nowrap; }
table table, td p { margin: 0; }

code, pre {
  font-family: "SF Mono", "DejaVu Sans Mono", Menlo, Consolas, monospace;
  font-size: 8.4pt;
}
code { background: var(--code); padding: 1pt 3.5pt; border-radius: 2.5pt; }
pre {
  background: var(--code); border: 0.6pt solid var(--rule); border-left: 2.5pt solid var(--accent);
  padding: 8pt 10pt; border-radius: 3pt; overflow-x: auto; break-inside: avoid;
  line-height: 1.45; margin: 8pt 0 12pt;
}
pre code { background: none; padding: 0; }

blockquote {
  margin: 8pt 0 12pt; padding: 7pt 11pt; background: #fbfcfd;
  border-left: 2.5pt solid var(--muted); color: var(--muted);
  font-size: 9.2pt; break-inside: avoid;
}
blockquote p:last-child { margin-bottom: 0; }
ul, ol { margin: 0 0 9pt; padding-left: 16pt; }
li { margin-bottom: 4pt; }
strong { font-weight: 650; }

.masthead { border-bottom: 2pt solid var(--accent); padding-bottom: 9pt; margin-bottom: 4pt; }
.masthead .kicker {
  font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size: 8pt; letter-spacing: 1.3pt; text-transform: uppercase;
  color: var(--muted); margin-bottom: 5pt;
}
.masthead .sub { color: var(--muted); font-size: 9.3pt; margin-top: 5pt; }
"""

HTML = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>The agents, and the models behind them</title>
<style>{CSS}</style></head>
<body>
<div class="masthead">
  <div class="kicker">AI E-Audit Platform &middot; Reference</div>
</div>
{body}
</body></html>
"""

out = pathlib.Path(sys.argv[1])
out.write_text(HTML)
print("html written", out, len(HTML), "bytes")

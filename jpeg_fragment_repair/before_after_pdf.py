"""Customer-facing BEFORE/AFTER PDF (Champlin Guys contact-sheet style: diagonal watermark, header/footer, letter @150 DPI,
8 pairs per page). Reuses font/watermark from ~/data-extractor-pro/tools/contact_sheet.py.
PREVDIR holds <NAME>_before.jpg / <NAME>_after.jpg previews (~700 px, auto-oriented), e.g.:
  for f in before/*.JPG; do b=$(basename $f .JPG); magick "$f" -auto-orient -resize 700x700 prev/${b}_before.jpg
     magick "$DELIVERED/$b.JPG" -auto-orient -resize 700x700 prev/${b}_after.jpg; done
"before" = the carved files (if they were deleted, regenerate them: start cluster from scan.pkl, contiguous, cut to size).
EDIT the EST dict (photos with thumbnail fill -> '*' footnote) and NOTE_BEFORE per job.
Usage: python3 -I before_after_pdf.py PREVDIR OUT.pdf "Title"   (write OUT next to, not inside, the delivery folder)"""
import sys, os, glob
from datetime import date
sys.path.insert(0, os.path.expanduser('~/data-extractor-pro/tools'))
from contact_sheet import font, watermark_layer, FONT, FONT_BOLD, DPI, PAGE_W, PAGE_H, MARGIN
from PIL import Image, ImageDraw
P = sys.argv[1]; OUT = sys.argv[2]; TITLE = sys.argv[3]
EST = {'IMG_0017': 'about 20% estimated', 'IMG_0022': '1% estimated', 'IMG_0099': '<1% estimated',
       'IMG_0025': '<1% estimated', 'IMG_0031': '<1% estimated', 'IMG_0032': '<1% estimated'}
NOTE_BEFORE = {'IMG_0033': 'held the wrong photo'}
names = sorted({os.path.basename(f)[:8] for f in glob.glob(f'{P}/*_after.jpg')})
HEADER_H = int(0.75 * DPI); FOOTER_H = int(0.45 * DPI)
PAIRS_X, ROWS = 2, 4; GAP = 14; PGAP = 34; ARROW = 26; CAP = 40
pair_w = (PAGE_W - 2 * MARGIN - (PAIRS_X - 1) * PGAP) // PAIRS_X
cell_w = (pair_w - ARROW) // 2
cell_h = (PAGE_H - 2 * MARGIN - HEADER_H - FOOTER_H - (ROWS - 1) * GAP) // ROWS
thumb_h = cell_h - CAP
per = PAIRS_X * ROWS; npages = -(-len(names) // per)
f_title = font(FONT_BOLD, 26); f_sub = font(FONT, 16); f_cap = font(FONT, 12); f_lab = font(FONT_BOLD, 13)
wm = {}
def place(page, d, path, x, y):
    d.rectangle((x, y, x + cell_w - 1, y + thumb_h - 1), fill=(240, 240, 240))
    im = Image.open(path).convert('RGBA'); im.thumbnail((cell_w, thumb_h), Image.LANCZOS)
    if im.size not in wm: wm[im.size] = watermark_layer(*im.size)
    im.alpha_composite(wm[im.size]); bg = Image.new('RGB', im.size, 'white'); bg.paste(im, mask=im.getchannel('A'))
    page.paste(bg, (x + (cell_w - im.width) // 2, y + (thumb_h - im.height) // 2))
pages = []
for p in range(npages):
    page = Image.new('RGB', (PAGE_W, PAGE_H), 'white'); d = ImageDraw.Draw(page)
    d.text((MARGIN, MARGIN), f"Champlin Guys Data Recovery — {TITLE}", font=f_title, fill=(20, 20, 20))
    d.text((MARGIN, MARGIN + 34), f"Before & after: {len(names)} damaged photos rebuilt from the memory card · {date.today():%B %d, %Y}",
           font=f_sub, fill=(90, 90, 90))
    d.text((MARGIN, MARGIN + 58), "Before = the photo as it first came off the card.  After = the same photo after our repair.",
           font=f_cap, fill=(110, 110, 110))
    d.line((MARGIN, MARGIN + HEADER_H - 6, PAGE_W - MARGIN, MARGIN + HEADER_H - 6), fill=(180, 180, 180), width=2)
    for i, n in enumerate(names[p * per:(p + 1) * per]):
        px, row = i % PAIRS_X, i // PAIRS_X
        x0 = MARGIN + px * (pair_w + PGAP); y = MARGIN + HEADER_H + row * (cell_h + GAP)
        place(page, d, f'{P}/{n}_before.jpg', x0, y)
        xa = x0 + cell_w + ARROW; place(page, d, f'{P}/{n}_after.jpg', xa, y)
        ay = y + thumb_h // 2; ax = x0 + cell_w + 4
        d.polygon([(ax, ay - 9), (ax + ARROW - 8, ay), (ax, ay + 9)], fill=(60, 140, 60))
        d.text((x0 + 2, y + thumb_h + 5), "BEFORE", font=f_lab, fill=(170, 30, 30))
        if n in NOTE_BEFORE: d.text((x0 + 62, y + thumb_h + 6), NOTE_BEFORE[n], font=f_cap, fill=(120, 120, 120))
        d.text((xa + 2, y + thumb_h + 5), "AFTER", font=f_lab, fill=(30, 120, 30))
        tag = n + '.JPG' + (' *' if n in EST else '')
        d.text((xa + cell_w - 2 - f_cap.getlength(tag), y + thumb_h + 6), tag, font=f_cap, fill=(60, 60, 60))
        if n in EST: d.text((xa + 2, y + thumb_h + 22), EST[n], font=f_cap, fill=(120, 120, 120))
    d.text((MARGIN, PAGE_H - MARGIN - 34),
           "* Rebuilt from the original data on the card; a small part that no longer existed was filled in from the camera's built-in preview.",
           font=f_cap, fill=(120, 120, 120))
    d.text((MARGIN, PAGE_H - MARGIN - 14), "All images are watermarked previews. Originals delivered without watermark.",
           font=f_cap, fill=(120, 120, 120))
    pg = f"Page {p + 1} of {npages}"; d.text((PAGE_W - MARGIN - f_cap.getlength(pg), PAGE_H - MARGIN - 14), pg, font=f_cap, fill=(120, 120, 120))
    pages.append(page)
pages[0].save(OUT, save_all=True, append_images=pages[1:], resolution=DPI, quality=85,
              title=f"Champlin Guys — {TITLE} — Before & After", author="Champlin Guys")
print(f"wrote {OUT}: {npages} pages, {len(names)} pairs")

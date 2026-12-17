"""Compare a (repaired) JPEG against its own EXIF thumbnail, per thumbnail row.
mean diff < ~8 and 0% bad rows (row diff > 25) = content matches the thumbnail everywhere.
Usage: thumbcheck.py file.jpg ..."""
import sys, io, os, numpy as np, subprocess
from PIL import Image, ImageFile
ImageFile.LOAD_TRUNCATED_IMAGES=True
def thumb(path):
    b=subprocess.run(['exiftool','-b','-ThumbnailImage',path],capture_output=True).stdout
    return Image.open(io.BytesIO(b)).convert('RGB') if b else None
def bands(path,orig=None):
    t=thumb(orig or path)
    im=Image.open(path); im.draft('RGB',(im.size[0]//8,im.size[1]//8)); im=im.convert('RGB').resize(t.size,Image.BILINEAR)
    a=np.asarray(im,float); b=np.asarray(t,float)
    d=np.abs(a-b).mean(axis=(1,2))   # per thumb row (120 rows)
    return d
if __name__=='__main__':
    for p in sys.argv[1:]:
        d=bands(p); rows=len(d)
        bad=(d>25).mean()
        print(os.path.basename(p), 'mean diff %.1f'%d.mean(), 'bad rows %.0f%%'%(100*bad), 'band means', ' '.join('%.0f'%x.mean() for x in np.array_split(d,12)))

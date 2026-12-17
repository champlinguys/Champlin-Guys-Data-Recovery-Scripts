"""EXIF thumbnail (via exiftool) as a YCbCr float array, for thumbnail-guided scoring."""
import io, numpy as np, subprocess
from PIL import Image
def thumb_ycc(path_or_bytes):
    if isinstance(path_or_bytes,bytes):
        b=subprocess.run(['exiftool','-b','-ThumbnailImage','-'],input=path_or_bytes,capture_output=True).stdout
    else:
        b=subprocess.run(['exiftool','-b','-ThumbnailImage',path_or_bytes],capture_output=True).stdout
    if not b: return None
    im=Image.open(io.BytesIO(b)).convert('YCbCr')
    return np.asarray(im,dtype=np.float32)

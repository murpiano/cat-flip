"""Generate icon.ico from raw/cat-flip-logo.png for PyInstaller and Inno Setup."""
import os
import sys

from PIL import Image

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'raw', 'cat-flip-logo.png')
OUT = 'icon.ico'
SIZES = [16, 32, 48, 64, 128, 256]

img = Image.open(SRC).convert('RGBA')
frames = [img.resize((s, s), Image.LANCZOS) for s in SIZES]
frames[0].save(OUT, format='ICO', sizes=[(s, s) for s in SIZES], append_images=frames[1:])
print('icon.ico created')

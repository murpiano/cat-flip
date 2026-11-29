"""Генерирует icon.ico для PyInstaller."""
from PIL import Image, ImageDraw, ImageFont


def _make(size: int) -> Image.Image:
    img = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    d   = ImageDraw.Draw(img)
    r   = max(2, size // 5)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=(41, 128, 185))

    # Текст KF — масштабируем шрифт к размеру иконки
    font_size = max(8, int(size * 0.44))
    font = None
    for path in ('C:/Windows/Fonts/arialbd.ttf', 'C:/Windows/Fonts/arial.ttf',
                 '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'):
        try:
            font = ImageFont.truetype(path, font_size)
            break
        except (IOError, OSError):
            continue
    if font is None:
        try:
            font = ImageFont.load_default(size=font_size)
        except TypeError:
            font = ImageFont.load_default()

    half  = size // 2
    pad   = max(1, size // 16)
    d.text((pad,         size // 6), 'K', fill=(255, 255, 255), font=font, anchor='lt')
    d.text((half + pad,  size // 6), 'F', fill=(241, 196,  15), font=font, anchor='lt')
    return img


if __name__ == '__main__':
    sizes  = [16, 32, 48, 64, 128, 256]
    images = [_make(s) for s in sizes]
    images[0].save(
        'icon.ico', format='ICO',
        sizes=[(s, s) for s in sizes],
        append_images=images[1:],
    )
    print('icon.ico created')

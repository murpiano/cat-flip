"""Генерирует icon.ico и картинки мастера Inno Setup из raw/.

Логотип (raw/cat-flip-logo.png, круглый значок) — везде, где иконка
маленькая и должна читаться как фирменный знак: трей (его catflip.py
грузит напрямую во время работы, этот скрипт его не трогает), exe,
панель задач, ярлыки в меню Пуск и на рабочем столе, сам инсталлятор
и деинсталлятор, маленькая картинка в углу на промежуточных окнах
мастера установки.

Картинка (raw/cat-flip.png, полная иллюстрация кота) — только на
большом баннере мастера установки (экраны "Добро пожаловать" и
"Завершено"), где достаточно места чтобы её разглядеть.
"""
import os

from PIL import Image

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'resources', 'logo')
_LOGO    = Image.open(os.path.join(_DIR, 'key-flip-logo.png')).convert('RGBA')
_PICTURE = Image.open(os.path.join(_DIR, 'key-flip.png')).convert('RGBA')

ICO_SIZES = [16, 32, 48, 64, 128, 256]


def _centered(src: Image.Image, size: tuple[int, int], bg=(255, 255, 255, 255)) -> Image.Image:
    """src, вписанный в холст размера size с полями и белым фоном."""
    canvas = Image.new('RGBA', size, bg)
    margin = int(min(size) * 0.12)
    target = (size[0] - 2 * margin, size[1] - 2 * margin)
    scale = min(target[0] / src.width, target[1] / src.height)
    new_sz = (max(1, int(src.width * scale)), max(1, int(src.height * scale)))
    resized = src.resize(new_sz, Image.LANCZOS)
    pos = ((size[0] - new_sz[0]) // 2, (size[1] - new_sz[1]) // 2)
    canvas.paste(resized, pos, resized)
    return canvas.convert('RGB')


def _square(src: Image.Image) -> Image.Image:
    """Вписывает src в квадратный холст (нужно для ровных размеров .ico)."""
    sz = max(src.width, src.height)
    canvas = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
    canvas.paste(src, ((sz - src.width) // 2, (sz - src.height) // 2), src)
    return canvas


# icon.ico — exe/панель задач, ярлыки Пуск/рабочий стол, инсталлятор, деинсталлятор
_square(_LOGO).save('icon.ico', format='ICO', sizes=[(s, s) for s in ICO_SIZES])
print('icon.ico created')

# Большой баннер мастера (Welcome/Finished) — полная картинка
_centered(_PICTURE, (164, 314)).save('wizard_large.bmp', format='BMP')
print('wizard_large.bmp created')

# Маленькая картинка в углу промежуточных окон мастера — логотип
_centered(_LOGO, (55, 58)).save('wizard_small.bmp', format='BMP')
print('wizard_small.bmp created')

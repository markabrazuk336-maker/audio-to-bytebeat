"""Windows terminal UI and scriptable audio conversion."""

import argparse
from dataclasses import replace
from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import wave
import webbrowser

from bytebeat_core import (LARGE_CODE, RATES, Options, convert, estimated_code_bytes,
                           expected_frames, prepared_audio, save_formula, source_info, write_wav)
from bytebeat_music import MUSIC_RATE, STYLES, Music, generate

VERSION = '2.0.0'
SITE = 'https://bytebeat.ficial.net/'
OUTPUT = Path(__file__).resolve().parent / 'output'
LOGO = r'''    _   _   _ ____ ___ ___    _____ ___
   / \ | | | |  _ \_ _/ _ \  |_   _/ _ \
  / _ \| | | | | | | | | | |   | || | | |
 / ___ \ |_| | |_| | | |_| |   | || |_| |
/_/   \_\___/|____/___\___/    |_| \___/
 ____  __   _______ _____ ____  _____    _  _____
| __ ) \ \ / /_   _| ____| __ )| ____|  / \|_   _|
|  _ \  \ V /  | | |  _| |  _ \|  _|   / _ \ | |
| |_) |  | |   | | | |___| |_) | |___ / ___ \| |
|____/   |_|   |_| |_____|____/|_____/_/   \_\_|'''
MENU = '''[1] Convert Audio to ByteBeat
[2] Convert Audio to FloatBeat
[3] ByteBeat Music Generator
[4] Audio Preview
[5] Settings
[6] Open Output Folder
[7] Open ByteBeat Website
[0] Exit'''


class Back(Exception):
    pass


def receive_path(raw):
    raw = raw.strip()
    if raw.startswith('& '):
        raw = raw[2:].lstrip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ('\"', "'"):
        raw = raw[1:-1]
    if not raw:
        raise ValueError('Путь не указан.')
    path = Path(raw).expanduser()
    if not path.is_file():
        raise ValueError(f'Файл не найден: {path}')
    return path


def details(info, source):
    label = 'M4A (decoded PCM)' if source.suffix.lower() == '.m4a' else info.file_format.name
    return (f'{info.duration:.2f} с | {info.sample_rate} Гц | '
            f'{info.nchannels} кан. | {label} | {info.sample_format_name}')


def check_outputs(paths, source=None):
    resolved = [p.resolve() for p in paths]
    if len(set(resolved)) != len(resolved) or (source and source.resolve() in resolved):
        raise ValueError('Входной и выходные файлы должны иметь разные пути.')
    for path in paths:
        if path.exists():
            raise ValueError(f'Файл уже существует: {path}')


def copy_formula(formula):
    clip = shutil.which('clip.exe')
    if clip is None:
        raise ValueError('Утилита Windows clip.exe недоступна.')
    subprocess.run([clip], input=formula.encode('ascii'), check=True)


def play(path):
    if sys.platform != 'win32':
        raise ValueError('Встроенное воспроизведение WAV доступно только на Windows.')
    import winsound
    winsound.PlaySound(str(path.resolve()), winsound.SND_FILENAME | winsound.SND_NODEFAULT)


def open_site():
    if not webbrowser.open(SITE):
        raise ValueError(f'Не удалось открыть браузер. Адрес: {SITE}')


def render_music(formula, frames, mode):
    node = shutil.which('node')
    if not node:
        raise ValueError('Для WAV-превью генератора нужен Node.js в PATH.')
    expr = 'Math.round(128+128*f(i))' if mode == 'floatbeat' else 'f(i)'
    script = (f'const f=t=>{formula},n={frames};'
              'for(let j=0;j<n;j+=65536){const b=Buffer.alloc(Math.min(n-j,65536));'
              f'for(let k=0;k<b.length;k++){{let i=j+k;b[k]=Math.max(0,Math.min(255,{expr}));}}'
              'process.stdout.write(b);}')
    proc = subprocess.run([node, '-'], input=script.encode('ascii'), capture_output=True)
    if proc.returncode or len(proc.stdout) != frames:
        raise ValueError('Node.js не смог отрисовать WAV: ' + proc.stderr.decode(errors='replace').strip())
    return proc.stdout


def seconds_arg(raw):
    return None if raw.lower() in ('all', 'всё', 'все') else float(raw.replace(',', '.'))


def main_cli(argv):
    parser = argparse.ArgumentParser(description='Аудио → формула JavaScript ByteBeat / Floatbeat (без FFmpeg).')
    parser.add_argument('input', type=Path, help='MP3, OGG Vorbis, WAV, FLAC, M4A (Windows)')
    parser.add_argument('-o', '--output', type=Path, help='Путь к .txt или .js')
    parser.add_argument('--rate', type=int, choices=RATES, default=48000)
    parser.add_argument('--bits', type=int, choices=(4, 8), default=8)
    duration = parser.add_mutually_exclusive_group()
    duration.add_argument('--seconds', type=float, default=15)
    duration.add_argument('--all', action='store_true', help='До конца файла')
    parser.add_argument('--start', type=float, default=0)
    parser.add_argument('--volume', type=float, default=1, help='Множитель 0–4')
    parser.add_argument('--bass', type=float, default=0, help='Усиление баса в дБ')
    parser.add_argument('--normalize', action='store_true')
    parser.add_argument('--no-loop', action='store_true')
    parser.add_argument('--mode', choices=('bytebeat', 'floatbeat'), default='bytebeat')
    parser.add_argument('--preview', type=Path, help='Сохранить WAV-превью')
    parser.add_argument('--copy', action='store_true')
    parser.add_argument('--play', action='store_true')
    parser.add_argument('--open-site', action='store_true')
    parser.add_argument('--version', action='version', version=VERSION)
    args = parser.parse_args(argv)
    opt = Options(args.rate, args.bits, args.start, None if args.all else args.seconds,
                  args.volume, args.bass, args.normalize, not args.no_loop, args.mode)
    if not args.input.is_file():
        raise ValueError(f'Файл не найден: {args.input}')
    output = args.output or args.input.with_suffix(f'.{opt.mode}.txt')
    check_outputs([output] + ([args.preview] if args.preview else []), args.input)
    with prepared_audio(args.input) as decoded:
        info = source_info(decoded)
        total = expected_frames(info, opt)
        print(details(info, args.input), flush=True)
        if total is None or estimated_code_bytes(total, opt.bits) >= LARGE_CODE:
            print('Предупреждение: формула может быть большой и перегрузить редактор сайта.', file=sys.stderr)
        formula, samples = convert(decoded, opt, info=info)
    save_formula(output, formula)
    if args.preview:
        write_wav(args.preview, samples, opt.rate)
    print(f'{output} | {len(formula)+1:,} байт | {len(samples)/opt.rate:.2f} с | {opt.mode}, {opt.rate} Гц')
    if args.copy:
        copy_formula(formula)
    if args.open_site:
        open_site()
    if args.play:
        audition(samples, opt.rate, args.preview)
    return 0


def audition(samples, rate, path=None):
    if path is not None:
        play(path)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / 'preview.wav'
            write_wav(wav, samples, rate)
            play(wav)


def tui():
    try:
        from rich import box
        from rich.console import Console
        from rich.panel import Panel
        from rich.progress import BarColumn, Progress, TaskProgressColumn, TextColumn
        from rich.text import Text
    except ImportError as exc:
        raise ValueError('Установите зависимости: python -m pip install -r requirements.txt') from exc

    c = Console()
    defaults = Options()
    last_preview = None

    def ask(label, default=None):
        suffix = f' [{default}]' if default is not None else ''
        c.print(Text(f'{label}{suffix} > ', style='cyan'), end='')
        raw = input().strip()
        if raw.lower() == ':q':
            raise Back
        return raw if raw else default

    def yes(label, default=False):
        while True:
            raw = str(ask(label + ' (y/n)', 'y' if default else 'n')).lower()
            if raw in ('y', 'yes', 'д', 'да', 'n', 'no', 'н', 'нет'):
                return raw in ('y', 'yes', 'д', 'да')
            c.print('Введите y или n.')

    def number(raw):
        return float(str(raw).replace(',', '.'))

    def settings(opt):
        c.print('Частоты: ' + ', '.join(map(str, RATES)))
        result = replace(opt, rate=int(ask('Гц', opt.rate)), bits=int(ask('Биты (4/8)', opt.bits)),
                         start=number(ask('Начало, с', opt.start)),
                         seconds=seconds_arg(str(ask('Длительность, с / all', 'all' if opt.seconds is None else opt.seconds))),
                         volume=number(ask('Громкость, ×', opt.volume)), bass=number(ask('Бас, дБ', opt.bass)),
                         normalize=yes('Нормализовать', opt.normalize), loop=yes('Зациклить', opt.loop))
        result.validate()
        return result

    def export(formula, stem, mode, rate, get_samples):
        nonlocal last_preview
        c.print(f'Код: {len(formula)+1:,} байт | {mode}, {rate} Гц')
        kinds = str(ask('Формат экспорта: txt / js / both / none', 'both')).lower()
        if kinds not in ('txt', 'js', 'both', 'none'):
            raise ValueError('Выберите txt, js, both или none.')
        save_preview = yes('Сохранить WAV-превью')
        listen = yes('Прослушать сейчас')
        clipboard = yes('Автоматически скопировать код', True)
        browser = yes('Открыть сайт')
        OUTPUT.mkdir(exist_ok=True)
        stamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
        base = OUTPUT / f'{stem[:80]}-{mode}-{rate}-{stamp}'
        for ext in ('txt', 'js'):
            if kinds in (ext, 'both'):
                path = Path(f'{base}.{ext}')
                save_formula(path, formula)
                c.print(Text(str(path)))
        if clipboard:
            try:
                copy_formula(formula)
                c.print('Код скопирован.')
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                c.print(Text(f'Буфер обмена: {exc}', style='yellow'))
        if browser:
            open_site()
        if save_preview or listen:
            with c.status('Подготовка WAV…'):
                samples = get_samples()
                if save_preview:
                    last_preview = Path(f'{base}.wav')
                    write_wav(last_preview, samples, rate)
                    c.print(Text(str(last_preview)))
            if listen:
                c.print('Воспроизведение…')
                audition(samples, rate, last_preview if save_preview else None)

    def convert_menu(mode):
        source = receive_path(ask('Введите путь или перетащите файл в терминал') or '')
        with prepared_audio(source) as decoded:
            info = source_info(decoded)
            c.print(Text(f'{source.name} | {details(info, source)}'))
            opt = settings(replace(defaults, mode=mode))
            total = expected_frames(info, opt)
            if total is None or estimated_code_bytes(total, opt.bits) >= LARGE_CODE:
                size = 'неизвестного размера' if total is None else f'около {estimated_code_bytes(total, opt.bits)/1048576:.1f} МиБ'
                c.print(f'[yellow]Формула {size}. Большой код может замедлить браузер.[/]')
                if not yes('Продолжить'):
                    return
            with Progress(TextColumn('{task.description}'), BarColumn(), TaskProgressColumn(), console=c) as bar:
                a = bar.add_task('Декодирование', total=total)
                b = bar.add_task('Обработка', total=total, visible=False)
                def tick(phase, frames):
                    if phase == 'decode':
                        bar.update(a, completed=frames)
                    else:
                        bar.update(b, completed=frames, total=bar.tasks[0].completed, visible=True)
                formula, samples = convert(decoded, opt, tick, info=info)
                bar.update(a, total=len(samples), completed=len(samples))
        export(formula, source.stem, mode, opt.rate, lambda: samples)

    def music_menu():
        names = tuple(STYLES)
        for i, style in enumerate(names, 1):
            c.print(f'{i}. {style}')
        i = int(ask('Стиль', 1))
        if not 1 <= i <= len(names):
            raise ValueError('Такого стиля нет.')
        style = names[i-1]
        opt = Music(style, number(ask('Темп, BPM', STYLES[style][0])), number(ask('Длительность, с', 32)),
                    number(ask('Глубина баса, 0–1', .9)), number(ask('Ударные, 0–1', .8)),
                    number(ask('Мелодия, 0–1', .55)), int(ask('Количество дропов', 2)),
                    yes('Зациклить', True), 'floatbeat' if yes('Режим Floatbeat') else 'bytebeat')
        formula, frames = generate(opt)
        export(formula, style.replace(' & ', ' and '), opt.mode, MUSIC_RATE,
               lambda: render_music(formula, frames, opt.mode))

    while True:
        c.print(Panel(Text(LOGO, style='bold bright_cyan'), title=f'Audio to ByteBeat v{VERSION}',
                      border_style='cyan', box=box.ROUNDED))
        c.print(Panel(Text(MENU), subtitle=':q — назад / выход', border_style='magenta'))
        try:
            choice = ask('Пункт', '0')
        except (Back, EOFError, KeyboardInterrupt):
            return 0
        if choice == '0':
            return 0
        try:
            if choice in ('1', '2'):
                convert_menu('bytebeat' if choice == '1' else 'floatbeat')
            elif choice == '3':
                music_menu()
            elif choice == '4':
                path = receive_path(str(ask('Путь к аудиофайлу', last_preview) or ''))
                with prepared_audio(path) as decoded:
                    info = source_info(decoded)
                    c.print(Text(details(info, path)))
                    preview_seconds = number(ask('Сколько секунд прослушать', 15))
                    opt = Options(seconds=preview_seconds)
                    _, samples = convert(decoded, opt, info=info)
                audition(samples, opt.rate)
            elif choice == '5':
                defaults = settings(defaults)
                c.print('Настройки сохранены для текущего сеанса.')
            elif choice == '6':
                OUTPUT.mkdir(exist_ok=True)
                os.startfile(str(OUTPUT))
            elif choice == '7':
                open_site()
            else:
                c.print('[yellow]Неизвестный пункт меню.[/]')
        except (Back, KeyboardInterrupt):
            c.print('Возврат в меню.')
        except EOFError:
            return 0
        except (ValueError, OSError, RuntimeError, OverflowError, wave.Error, subprocess.SubprocessError) as exc:
            c.print(Text(f'Ошибка: {exc}', style='bold red'))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        return main_cli(argv) if argv else tui()
    except (ValueError, OSError, RuntimeError, OverflowError, wave.Error, subprocess.SubprocessError) as exc:
        print(f'Ошибка: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('Конвертация прервана.', file=sys.stderr)
        return 130


if __name__ == '__main__':
    sys.exit(main())

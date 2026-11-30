# Audio to ByteBeat

Конвертер аудио в формулу JavaScript для ByteBeat или Floatbeat, без FFmpeg. Поддерживает MP3, OGG Vorbis, WAV и FLAC. Для M4A нужны Windows, Windows PowerShell и системный декодер для исходного файла.

## Запуск

```sh
python -m pip install -r requirements.txt
python audio_to_bytebeat.py "track.mp3" --seconds 15 --rate 8000 -o formula.js --preview preview.wav
```

Для интерактивного меню запустите `python audio_to_bytebeat.py` без аргументов (на Windows можно открыть `START.bat`). Все параметры доступны через `python audio_to_bytebeat.py --help`.

Формулу можно вставить в [ByteBeat Composer](https://bytebeat.ficial.net/), выбрав ту же частоту дискретизации и режим, что при конвертации.

# Potato Driver Tuner — Fortnite Profile

Утилита с графическим интерфейсом на Python (`CustomTkinter`) для настройки профиля видеодрайвера (**NVIDIA**, **AMD**, **Intel**) под максимальную производительность и «potato»-режим (LOD Bias, отключение анизотропной фильтрации и тесселяции, режим максимальной производительности) **без модификации файлов игры и без вмешательства в память/процесс Fortnite**.

## Возможности
- **Автоопределение GPU** (NVIDIA, AMD, Intel) через PowerShell/WMI с выводом статуса поддержки.
- **Ползунок `Potato Level` (1–5)** для профиля `FortniteClient-Win64-Shipping.exe`:
  - **NVIDIA**: генерация `.nip`-профиля (LOD Bias от `+1.0` до `+12.0`, отключение анизотропной фильтрации, High Performance) и автоприменение через `nvidiaProfileInspector.exe` (если он находится рядом с программой).
  - **AMD**: безопасная запись параметров качества текстур / отключения тесселяции / LOD в ветку драйвера в реестре с обязательным бэкапом.
  - **Intel**: включение схемы электропитания высокой производительности, бэкап ветки реестра и подсказки по `Resolution Scale`.
- **Обязательный бэкап и откат**: перед любыми изменениями создаётся резервная копия в папке `backup/`, а кнопка **«Откатить всё назад»** восстанавливает исходные настройки.

## Установка и запуск из исходников

```powershell
pip install -r requirements.txt
python potato_tuner.py
```

## Сборка в единый `.exe`

```powershell
pyinstaller --noconfirm --onefile --windowed --uac-admin --collect-all customtkinter --name "PotatoDriverTuner" potato_tuner.py
```

Готовый файл появится в `dist\PotatoDriverTuner.exe`.

## Использование
1. Запустите `PotatoDriverTuner.exe` (потребуются права администратора для работы с реестром AMD/Intel).
2. Для автоматического применения профиля на **NVIDIA** положите `nvidiaProfileInspector.exe` в одну папку с `PotatoDriverTuner.exe`.
3. Выберите `Potato Level` и нажмите **«Применить Potato-профиль (с бэкапом)»**.
4. Для возврата исходных параметров нажмите **«Откатить всё назад»**.

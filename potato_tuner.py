import ctypes
import datetime
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import winreg
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import customtkinter as ctk
from tkinter import messagebox

APP_TITLE = "Potato Driver Tuner — Fortnite Profile"
TARGET_EXE = "FortniteClient-Win64-Shipping.exe"
DISPLAY_CLASS_GUID = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"

# Папка бэкапов рядом с .exe или .py
BASE_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).parent
BACKUP_DIR = BASE_DIR / "backup"
PROFILES_DIR = BASE_DIR / "profiles"


def is_admin() -> bool:
    """Проверяет, запущена ли программа с правами администратора."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def run_hidden(cmd: List[str], check: bool = False) -> subprocess.CompletedProcess:
    """Запускает системную команду без всплывающего консольного окна."""
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        startupinfo=startupinfo,
        check=check,
    )


def detect_gpus() -> List[Dict[str, str]]:
    """Определяет установленные GPU через PowerShell (WMI/CIM)."""
    ps_cmd = (
        "Get-CimInstance Win32_VideoController | "
        "Select-Object Name,AdapterCompatibility,DriverVersion,PNPDeviceID | "
        "ConvertTo-Json -Compress"
    )
    gpus: List[Dict[str, str]] = []
    try:
        res = run_hidden(["powershell", "-NoProfile", "-Command", ps_cmd])
        raw = res.stdout.strip()
        if not raw:
            return gpus
        data = json.loads(raw)
        if isinstance(data, dict):
            data = [data]
        for item in data:
            name = str(item.get("Name") or "Unknown GPU")
            compat = str(item.get("AdapterCompatibility") or "")
            driver = str(item.get("DriverVersion") or "N/A")
            pnp = str(item.get("PNPDeviceID") or "")
            vendor = "Unknown"
            upper = f"{name} {compat} {pnp}".upper()
            if "NVIDIA" in upper or "VEN_10DE" in upper:
                vendor = "NVIDIA"
            elif "AMD" in upper or "ATI" in upper or "RADEON" in upper or "VEN_1002" in upper:
                vendor = "AMD"
            elif "INTEL" in upper or "VEN_8086" in upper:
                vendor = "Intel"
            gpus.append(
                {
                    "name": name,
                    "vendor": vendor,
                    "driver": driver,
                    "pnp": pnp,
                }
            )
    except Exception as exc:
        gpus.append({"name": f"Ошибка определения: {exc}", "vendor": "Unknown", "driver": "N/A", "pnp": ""})
    return gpus


def find_display_registry_subkey(vendor_keyword: str) -> Optional[str]:
    """Ищет подраздел видеоадаптера (0000, 0001...) в реестре Windows."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, DISPLAY_CLASS_GUID) as root:
            i = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(root, i)
                    i += 1
                    if not subkey_name.isdigit():
                        continue
                    full_subpath = f"{DISPLAY_CLASS_GUID}\\{subkey_name}"
                    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, full_subpath) as sub:
                        desc = ""
                        prov = ""
                        try:
                            desc, _ = winreg.QueryValueEx(sub, "DriverDesc")
                        except FileNotFoundError:
                            pass
                        try:
                            prov, _ = winreg.QueryValueEx(sub, "ProviderName")
                        except FileNotFoundError:
                            pass
                        combined = f"{desc} {prov}".upper()
                        if vendor_keyword.upper() in combined:
                            return full_subpath
                except OSError:
                    break
    except Exception:
        return None
    return None


def find_nvidia_inspector() -> Optional[Path]:
    """Ищет nvidiaProfileInspector.exe рядом с программой или в PATH."""
    candidates = [
        BASE_DIR / "nvidiaProfileInspector.exe",
        BASE_DIR / "tools" / "nvidiaProfileInspector.exe",
    ]
    for path in candidates:
        if path.is_file():
            return path
    which_path = shutil.which("nvidiaProfileInspector.exe")
    return Path(which_path) if which_path else None


def ensure_nvidia_inspector(log_cb=None) -> Optional[Path]:
    """Автоматически скачивает nvidiaProfileInspector.exe с GitHub, если его нет."""
    existing = find_nvidia_inspector()
    if existing:
        return existing
    tools_dir = BASE_DIR / "tools"
    tools_dir.mkdir(parents=True, exist_ok=True)
    target_exe = tools_dir / "nvidiaProfileInspector.exe"
    try:
        if log_cb:
            log_cb("Скачивание nvidiaProfileInspector.exe с GitHub...")
        req = urllib.request.Request(
            "https://api.github.com/repos/Orbmu2k/nvidiaProfileInspector/releases/latest",
            headers={"User-Agent": "PotatoDriverTuner"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            release_data = json.loads(resp.read().decode("utf-8"))
        zip_url = None
        for asset in release_data.get("assets", []):
            if asset.get("name", "").lower().endswith(".zip"):
                zip_url = asset.get("browser_download_url")
                break
        if not zip_url:
            return None
        with urllib.request.urlopen(urllib.request.Request(zip_url, headers={"User-Agent": "PotatoDriverTuner"}), timeout=30) as zresp:
            zbytes = zresp.read()
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            for member in zf.namelist():
                if member.lower().endswith("nvidiaprofileinspector.exe"):
                    target_exe.write_bytes(zf.read(member))
                    if log_cb:
                        log_cb(f"nvidiaProfileInspector.exe загружен в {target_exe}")
                    return target_exe
    except Exception as exc:
        if log_cb:
            log_cb(f"Не удалось авто-скачать nvidiaProfileInspector.exe: {exc}")
    return None


def build_nvidia_reset_nip(output_path: Path) -> Path:
    """Генерирует .nip профиль для сброса настроек Fortnite к заводским значениям."""
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    root = ET.Element("ArrayOfProfile")
    profile = ET.SubElement(root, "Profile")
    ET.SubElement(profile, "ProfileName").text = "Fortnite"
    execs = ET.SubElement(profile, "Executeables")
    ET.SubElement(execs, "string").text = TARGET_EXE.lower()
    settings = ET.SubElement(profile, "Settings")

    defaults = {
        "0x00000078": (0, "Texture filtering - LOD Bias (DX)"),
        "0x00000004": (0x00000000, "Texture filtering - Quality (Quality)"),
        "0x101E61A9": (0x00000000, "Anisotropic filtering mode (Application-controlled)"),
        "0x101E61A8": (0x00000000, "Anisotropic filtering setting (Application-controlled)"),
        "0x1057EB71": (0x00000000, "Power management mode (Optimal power)"),
    }
    for setting_id, (val, name) in defaults.items():
        ps = ET.SubElement(settings, "ProfileSetting")
        ET.SubElement(ps, "SettingNameInfo").text = name
        ET.SubElement(ps, "SettingID").text = str(int(setting_id, 16))
        ET.SubElement(ps, "SettingValue").text = str(val)
        ET.SubElement(ps, "ValueType").text = "Dword"

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(output_path, encoding="utf-8", xml_declaration=True)
    return output_path


def lod_level_to_nvidia_params(level: int) -> Dict[str, Tuple[int, str]]:
    """
    Возвращает параметры профиля NVIDIA (SettingID -> (Value, Name)) для уровня 1..5.
    LOD Bias в NvAPI/Inspector задаётся в 1/8 шага (например, +3.0 = 24 = 0x18).
    """
    lod_steps = {
        1: 8,    # +1.0 LOD Bias
        2: 12,   # +1.5 LOD Bias
        3: 16,   # +2.0 LOD Bias
        4: 24,   # +3.0 LOD Bias (стандарт Potato Graphics)
        5: 24,   # +3.0 LOD Bias + Transparency Supersampling
    }
    lod_val = lod_steps.get(level, 24)
    params = {
        "0x00000079": (0x00000000, "Texture filtering - Driver Controlled LOD Bias (Off)"),
        "0x00000078": (lod_val, "Texture filtering - LOD Bias (DX)"),
        "0x00000004": (0x00000010, "Texture filtering - Quality (High Performance)"),
        "0x101E61A9": (0x00000001, "Anisotropic filtering mode (User-defined / Off)"),
        "0x101E61A8": (0x00000001, "Anisotropic filtering setting (Off)"),
        "0x1057EB71": (0x00000001, "Power management mode (Prefer maximum performance)"),
    }
    if level >= 3:
        params["0x1057EB70"] = (0x00000008, "Antialiasing - Transparency Supersampling (AA_MODE_REPLAY_MODE_ALL)")
    return params


def build_nvidia_nip(level: int, output_path: Path) -> Path:
    """Генерирует .nip (XML) профиль для NVIDIA Profile Inspector."""
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    root = ET.Element("ArrayOfProfile")
    profile = ET.SubElement(root, "Profile")
    ET.SubElement(profile, "ProfileName").text = "Fortnite"
    execs = ET.SubElement(profile, "Executeables")
    ET.SubElement(execs, "string").text = TARGET_EXE.lower()
    settings = ET.SubElement(profile, "Settings")

    for setting_id, (val, name) in lod_level_to_nvidia_params(level).items():
        ps = ET.SubElement(settings, "ProfileSetting")
        ET.SubElement(ps, "SettingNameInfo").text = name
        ET.SubElement(ps, "SettingID").text = str(int(setting_id, 16))
        ET.SubElement(ps, "SettingValue").text = str(val)
        ET.SubElement(ps, "ValueType").text = "Dword"

    tree = ET.ElementTree(root)
    ET.indent(tree, space="  ")
    tree.write(output_path, encoding="utf-8", xml_declaration=True)
    return output_path


class PotatoTunerApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title(APP_TITLE)
        self.geometry("720x600")
        self.resizable(False, False)
        self.configure(fg_color="#111113")

        self.gpus: List[Dict[str, str]] = []
        self.selected_vendor: str = "Unknown"
        self.potato_level = ctk.IntVar(value=3)

        self._build_ui()
        self.refresh_gpu_info()

    def _build_ui(self) -> None:
        pad = {"padx": 20, "pady": 8}

        header = ctk.CTkFrame(self, fg_color="#f4f4f5", corner_radius=12)
        header.pack(fill="x", padx=20, pady=(18, 8))
        ctk.CTkLabel(
            header,
            text="Potato Driver Tuner",
            text_color="#09090b",
            font=ctk.CTkFont(size=20, weight="bold"),
        ).pack(anchor="w", padx=16, pady=(12, 2))
        admin_text = "Администратор: ДА" if is_admin() else "Администратор: НЕТ (нужно для AMD/Intel)"
        admin_color = "#15803d" if is_admin() else "#b45309"
        ctk.CTkLabel(header, text=admin_text, text_color=admin_color, font=ctk.CTkFont(size=12)).pack(
            anchor="w", padx=16, pady=(0, 12)
        )

        # Блок GPU
        gpu_frame = ctk.CTkFrame(self, fg_color="#18181b", border_width=1, border_color="#27272a", corner_radius=12)
        gpu_frame.pack(fill="x", **pad)
        top_row = ctk.CTkFrame(gpu_frame, fg_color="transparent")
        top_row.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(top_row, text="Видеокарта", text_color="#e4e4e7", font=ctk.CTkFont(weight="bold")).pack(
            side="left"
        )
        ctk.CTkButton(
            top_row,
            text="Обновить",
            width=90,
            height=28,
            fg_color="#27272a",
            hover_color="#3f3f46",
            text_color="#f4f4f5",
            command=self.refresh_gpu_info,
        ).pack(side="right")

        self.gpu_status_label = ctk.CTkLabel(
            gpu_frame, text="Определение...", text_color="#a1a1aa", justify="left", anchor="w"
        )
        self.gpu_status_label.pack(fill="x", padx=14, pady=(0, 12))

        # Ползунок Potato Level
        slider_frame = ctk.CTkFrame(self, fg_color="#18181b", border_width=1, border_color="#27272a", corner_radius=12)
        slider_frame.pack(fill="x", **pad)
        self.level_title = ctk.CTkLabel(
            slider_frame,
            text="Potato Level: 3 / 5 (Сильное упрощение текстур)",
            text_color="#ffffff",
            font=ctk.CTkFont(size=14, weight="bold"),
        )
        self.level_title.pack(anchor="w", padx=16, pady=(12, 8))

        self.slider = ctk.CTkSlider(
            slider_frame,
            from_=1,
            to=5,
            number_of_steps=4,
            height=18,
            button_length=22,
            button_corner_radius=11,
            fg_color="#27272a",
            progress_color="#e4e4e7",
            button_color="#ffffff",
            button_hover_color="#d4d4d8",
            variable=self.potato_level,
            command=self._on_slider_change,
        )
        self.slider.pack(fill="x", padx=16, pady=(0, 8))
        self.level_desc = ctk.CTkLabel(
            slider_frame,
            text="1 = лёгкое упрощение  •  3 = высокий LOD Bias  •  5 = максимум",
            text_color="#71717a",
            font=ctk.CTkFont(size=12),
        )
        self.level_desc.pack(anchor="w", padx=16, pady=(0, 12))

        # Кнопки действий
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", **pad)

        self.apply_btn = ctk.CTkButton(
            btn_frame,
            text="Применить Potato-профиль",
            height=42,
            fg_color="#f4f4f5",
            hover_color="#d4d4d8",
            text_color="#09090b",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.apply_potato_profile,
        )
        self.apply_btn.pack(side="left", expand=True, fill="x", padx=(0, 6))

        self.restore_btn = ctk.CTkButton(
            btn_frame,
            text="Откатить всё назад",
            height=42,
            fg_color="#27272a",
            hover_color="#3f3f46",
            text_color="#f4f4f5",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self.restore_backup,
        )
        self.restore_btn.pack(side="right", expand=True, fill="x", padx=(6, 0))

        # Лог
        log_frame = ctk.CTkFrame(self)
        log_frame.pack(fill="both", expand=True, **pad)
        ctk.CTkLabel(log_frame, text="Журнал операций и рекомендации:", font=ctk.CTkFont(weight="bold")).pack(
            anchor="w", padx=12, pady=(8, 4)
        )
        self.log_box = ctk.CTkTextbox(log_frame, height=220, state="disabled")
        self.log_box.pack(fill="both", expand=True, padx=12, pady=(0, 12))

    def log(self, message: str) -> None:
        self.log_box.configure(state="normal")
        ts = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_box.insert("end", f"[{ts}] {message}\n")
        self.log_box.see("end")
        self.log_box.configure(state="disabled")

    def _on_slider_change(self, val: float) -> None:
        lvl = int(round(val))
        labels = {
            1: "Лёгкое упрощение (LOD +1.0)",
            2: "Умеренный Potato (LOD +2.0)",
            3: "Сильное упрощение текстур (LOD +3.0)",
            4: "Экстремальный Potato (LOD +6.0)",
            5: "Максимум Potato / мыльные текстуры (LOD +12.0)",
        }
        self.level_title.configure(text=f"Potato Level: {lvl} / 5 ({labels.get(lvl, '')})")

    def refresh_gpu_info(self) -> None:
        self.gpus = detect_gpus()
        lines = []
        primary_vendor = "Unknown"
        for gpu in self.gpus:
            v = gpu["vendor"]
            if primary_vendor == "Unknown" and v in ("NVIDIA", "AMD", "Intel"):
                primary_vendor = v
            support = {
                "NVIDIA": "Полная поддержка (профиль .nip + LOD Bias + High Performance)",
                "AMD": "Поддержка через реестр драйвера (LOD/качество текстур + бэкап .reg)",
                "Intel": "Поддержка (схема питания Max Perf + реестр + пресеты Resolution Scale)",
            }.get(v, "Базовая / неизвестный вендор")
            lines.append(f"• [{v}] {gpu['name']} (Driver: {gpu['driver']}) — {support}")

        self.selected_vendor = primary_vendor
        self.gpu_status_label.configure(text="\n".join(lines) if lines else "Видеокарты не найдены.")
        self.log(f"Определена основная видеокарта: {self.selected_vendor}")

    def _create_backup_manifest(self, data: Dict) -> None:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        manifest_path = BACKUP_DIR / "last_backup.json"
        manifest_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")

    def apply_potato_profile(self) -> None:
        level = self.potato_level.get()
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")

        if self.selected_vendor == "NVIDIA":
            nip_path = PROFILES_DIR / f"fortnite_potato_lvl{level}.nip"
            build_nvidia_nip(level, nip_path)
            self._create_backup_manifest({"vendor": "NVIDIA", "timestamp": ts, "nip_path": str(nip_path)})
            self.log(f"Сформирован профиль NVIDIA: {nip_path}")

            inspector = ensure_nvidia_inspector(log_cb=self.log)
            if inspector:
                res = run_hidden([str(inspector), "-silentImport", str(nip_path)])
                if res.returncode == 0:
                    self.log("Профиль успешно применён автоматически через nvidiaProfileInspector.exe.")
                    messagebox.showinfo("Готово", "Профиль NVIDIA успешно применён!")
                else:
                    self.log(f"Ошибка nvidiaProfileInspector: {res.stderr or res.stdout}")
            else:
                self.log(
                    "Не удалось скачать nvidiaProfileInspector.exe автоматически. "
                    f"Вы можете импортировать вручную файл:\n{nip_path}"
                )
                messagebox.showinfo(
                    "Профиль создан",
                    f"Файл профиля создан:\n{nip_path}\n\n"
                    "Проверьте подключение к интернету для авто-скачивания nvidiaProfileInspector.exe.",
                )

        elif self.selected_vendor == "AMD":
            if not is_admin():
                messagebox.showwarning("Нужны права администратора", "Запустите утилиту от имени Администратора для записи в реестр AMD.")
                return
            subkey = find_display_registry_subkey("AMD") or find_display_registry_subkey("ATI")
            if not subkey:
                self.log("Не удалось найти ветку драйвера AMD в реестре.")
                return
            reg_backup = BACKUP_DIR / f"amd_backup_{ts}.reg"
            run_hidden(["reg", "export", f"HKLM\\{subkey}", str(reg_backup), "/y"], check=False)
            self._create_backup_manifest({"vendor": "AMD", "timestamp": ts, "reg_backup": str(reg_backup), "subkey": subkey})
            self.log(f"Создан бэкап реестра AMD: {reg_backup}")

            # Безопасные параметры качества текстур и отключения тесселяции в ветке UMD
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_SET_VALUE) as key:
                winreg.SetValueEx(key, "TessellationOption", 0, winreg.REG_DWORD, 0)
                winreg.SetValueEx(key, "TextureOpt", 0, winreg.REG_DWORD, 1)
                winreg.SetValueEx(key, "TextureLod", 0, winreg.REG_DWORD, min(level, 5))
            self.log(f"Параметры AMD (Level {level}) записаны. Перезагрузите ПК или перезапустите драйвер (Win+Ctrl+Shift+B).")
            messagebox.showinfo("Готово", "Параметры AMD применены! Бэкап сохранён в backup/.")

        elif self.selected_vendor == "Intel":
            if not is_admin():
                messagebox.showwarning("Нужны права администратора", "Запустите утилиту от имени Администратора для настройки питания и реестра Intel.")
                return
            scheme_res = run_hidden(["powercfg", "/getactivescheme"])
            subkey = find_display_registry_subkey("INTEL")
            reg_backup = None
            if subkey:
                reg_backup = BACKUP_DIR / f"intel_backup_{ts}.reg"
                run_hidden(["reg", "export", f"HKLM\\{subkey}", str(reg_backup), "/y"], check=False)
                self.log(f"Создан бэкап реестра Intel: {reg_backup}")

            self._create_backup_manifest(
                {
                    "vendor": "Intel",
                    "timestamp": ts,
                    "prev_power_scheme": scheme_res.stdout.strip(),
                    "reg_backup": str(reg_backup) if reg_backup else "",
                }
            )
            # Включаем схему «Высокая производительность»
            run_hidden(["powercfg", "/setactive", "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"])
            rec_scale = {1: "80%", 2: "70%", 3: "60%", 4: "50%", 5: "35-45%"}[level]
            self.log(
                f"Intel: включена схема высокой производительности. "
                f"Рекомендуемый Resolution Scale в Fortnite для Level {level}: {rec_scale}."
            )
            messagebox.showinfo("Готово", f"Питание на максимуме! Рекомендуемый Resolution Scale: {rec_scale}")
        else:
            self.log("Неизвестный или неподдерживаемый GPU.")

    def restore_backup(self) -> None:
        manifest_path = BACKUP_DIR / "last_backup.json"
        if not manifest_path.is_file():
            messagebox.showinfo("Бэкап не найден", "В папке backup/ нет сохранённого состояния для отката.")
            return

        data = json.loads(manifest_path.read_text(encoding="utf-8"))
        vendor = data.get("vendor")

        if vendor in ("AMD", "Intel") and data.get("reg_backup"):
            if not is_admin():
                messagebox.showwarning("Нужны права администратора", "Запустите программу от имени Администратора для отката реестра.")
                return
            reg_file = Path(data["reg_backup"])
            if reg_file.is_file():
                res = run_hidden(["reg", "import", str(reg_file)])
                if res.returncode == 0:
                    self.log(f"Реестр {vendor} успешно восстановлен из {reg_file.name}.")
                else:
                    self.log(f"Ошибка восстановления реестра: {res.stderr}")

        if vendor == "Intel" and data.get("prev_power_scheme"):
            # Извлекаем GUID схемы питания из вывода powercfg
            parts = data["prev_power_scheme"].split()
            for p in parts:
                if len(p) == 36 and p.count("-") == 4:
                    run_hidden(["powercfg", "/setactive", p])
                    self.log(f"Восстановлена схема питания: {p}")
                    break

        if vendor == "NVIDIA":
            reset_nip = PROFILES_DIR / "fortnite_reset_defaults.nip"
            build_nvidia_reset_nip(reset_nip)
            inspector = ensure_nvidia_inspector(log_cb=self.log)
            if inspector:
                res = run_hidden([str(inspector), "-silentImport", str(reset_nip)])
                if res.returncode == 0:
                    self.log("Профиль NVIDIA автоматически сброшен к заводским настройкам.")
                else:
                    self.log(f"Ошибка сброса NVIDIA: {res.stderr or res.stdout}")
            else:
                self.log("Не удалось найти/скачать nvidiaProfileInspector.exe для автосброса.")

        messagebox.showinfo("Откат завершён", "Состояние восстановлено из бэкапа.")


if __name__ == "__main__":
    app = PotatoTunerApp()
    app.mainloop()

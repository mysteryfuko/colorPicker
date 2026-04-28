"""
颜色选择器 - Windows屏幕取色工具

功能：
1. 按下热键（默认Ctrl+Alt+C）获取鼠标当前位置的屏幕颜色
2. 显示颜色信息（HEX、RGB、中文颜色名称）
3. 点击浮动窗口可复制HEX值到剪贴板
4. 支持系统托盘图标，可更改热键、设置自启动
"""

import ctypes
import json
import math
from pathlib import Path
import sys
import tkinter as tk
from tkinter import ttk
from tkinter import messagebox
from tkinter import simpledialog
import queue
import threading
import winreg

# 尝试导入PIL用于生成托盘图标图片
try:
    from PIL import Image, ImageDraw
except Exception:
    Image = None
    ImageDraw = None

# 尝试导入pystray用于系统托盘图标
try:
    import pystray
except Exception:
    pystray = None

# 尝试导入keyboard用于全局热键（需要管理员权限）
try:
    import keyboard  # pip install keyboard
except Exception:
    keyboard = None


# Windows API 句柄
user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32


def _ensure_utf8_stdout() -> None:
    """确保stdout使用UTF-8编码，防止中文输出乱码"""
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def _app_base_dir() -> Path:
    """
    获取应用程序的基础目录
    - 打包后的exe使用sys._MEIPASS（PyInstaller临时目录）
    - 开发环境使用脚本所在目录
    """
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _is_autostart_enabled() -> bool:
    """检查是否已开启开机自启动"""
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    value_name = "ColorPicker"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_READ) as key:
            winreg.QueryValueEx(key, value_name)
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def _set_autostart(enable: bool) -> None:
    """
    设置开机自启动
    :param enable: True=启用自启动，False=禁用自启动
    """
    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    value_name = "ColorPicker"
    exe_path = str(Path(sys.executable).resolve())

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        run_key,
        0,
        winreg.KEY_READ | winreg.KEY_WRITE,
    ) as key:
        if enable:
            # 添加自启动项
            winreg.SetValueEx(key, value_name, 0, winreg.REG_SZ, exe_path)
        else:
            # 删除自启动项
            try:
                winreg.DeleteValue(key, value_name)
            except FileNotFoundError:
                pass


# Windows坐标点结构体
class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def get_mouse_pos() -> tuple[int, int]:
    """获取当前鼠标位置"""
    pt = POINT()
    if not user32.GetCursorPos(ctypes.byref(pt)):
        raise RuntimeError("Cannot get mouse position")
    return int(pt.x), int(pt.y)


def get_pixel_rgb(x: int, y: int) -> tuple[int, int, int]:
    """
    获取指定坐标处的屏幕像素颜色
    :param x: 屏幕X坐标
    :param y: 屏幕Y坐标
    :return: (R, G, B) 元组，值为0-255
    """
    # 获取整个屏幕的设备上下文
    hdc = user32.GetDC(None)
    if not hdc:
        raise RuntimeError("Cannot get screen DC")
    try:
        # 获取像素颜色（COLORREF格式：0x00BBGGRR）
        colorref = gdi32.GetPixel(hdc, x, y)
        if colorref == -1:
            raise RuntimeError("Cannot read pixel color")
        # 提取RGB分量
        r = colorref & 0xFF
        g = (colorref >> 8) & 0xFF
        b = (colorref >> 16) & 0xFF
        return int(r), int(g), int(b)
    finally:
        # 释放设备上下文
        user32.ReleaseDC(None, hdc)


def rgb_to_hex(r: int, g: int, b: int) -> str:
    """将RGB转换为HEX颜色代码（如#FF0000）"""
    return f"#{r:02X}{g:02X}{b:02X}"


def _srgb_to_linear(c: float) -> float:
    """将sRGB颜色转换为线性颜色空间（用于计算相对亮度）"""
    c = c / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _relative_luminance(r: int, g: int, b: int) -> float:
    """
    计算颜色的相对亮度（Relative Luminance）
    用于确定文字在高亮背景上的可见性
    """
    R = _srgb_to_linear(r)
    G = _srgb_to_linear(g)
    B = _srgb_to_linear(b)
    return 0.2126 * R + 0.7152 * G + 0.0722 * B


def _hsv(r: int, g: int, b: int) -> tuple[float, float, float]:
    """将RGB颜色转换为HSV（色调、饱和度、亮度）"""
    rf, gf, bf = r / 255.0, g / 255.0, b / 255.0
    mx = max(rf, gf, bf)
    mn = min(rf, gf, bf)
    diff = mx - mn
    if diff == 0:
        h = 0.0
    elif mx == rf:
        h = (60 * ((gf - bf) / diff) + 360) % 360
    elif mx == gf:
        h = (60 * ((bf - rf) / diff) + 120) % 360
    else:
        h = (60 * ((rf - gf) / diff) + 240) % 360
    s = 0.0 if mx == 0 else diff / mx
    v = mx
    return h, s, v


DEFAULT_PALETTE: list[tuple[str, tuple[int, int, int]]] = [
    ("Black", (0, 0, 0)),
    ("White", (255, 255, 255)),
    ("Gray", (128, 128, 128)),
    ("Silver", (192, 192, 192)),
    ("Red", (255, 0, 0)),
    ("DarkRed", (139, 0, 0)),
    ("Pink", (255, 192, 203)),
    ("Orange", (255, 165, 0)),
    ("Brown", (165, 42, 42)),
    ("Yellow", (255, 255, 0)),
    ("Khaki", (240, 230, 140)),
    ("Green", (0, 128, 0)),
    ("LightGreen", (144, 238, 144)),
    ("Cyan", (0, 255, 255)),
    ("Blue", (0, 0, 255)),
    ("DarkBlue", (0, 0, 139)),
    ("SkyBlue", (135, 206, 235)),
    ("Purple", (128, 0, 128)),
    ("Magenta", (255, 0, 255)),
    ("Gold", (255, 215, 0)),
]

PALETTE: list[tuple[str, tuple[int, int, int]]] = DEFAULT_PALETTE


def _dist_rgb(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def load_palette_from_json(path: Path) -> list[tuple[str, tuple[int, int, int]]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("color.json root must be array")

    palette: list[tuple[str, tuple[int, int, int]]] = []
    seen: set[tuple[int, int, int]] = set()

    for item in raw:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        rgb = item.get("rgb")
        if not isinstance(name, str) or not name.strip():
            continue
        if (
            not isinstance(rgb, list)
            or len(rgb) != 3
            or any((not isinstance(x, int)) for x in rgb)
            or any((x < 0 or x > 255) for x in rgb)
        ):
            continue

        key = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
        if key in seen:
            continue
        seen.add(key)
        palette.append((name.strip(), key))

    if not palette:
        raise ValueError("color.json has no valid colors")
    return palette


def nearest_color_name_zh(r: int, g: int, b: int, palette: list[tuple[str, tuple[int, int, int]]]) -> str:
    best_name = palette[0][0]
    best_d = 1e18
    for name, rgb in palette:
        d = _dist_rgb((r, g, b), rgb)
        if d < best_d:
            best_d = d
            best_name = name
    return best_name


def _clamp(n: int, lo: int, hi: int) -> int:
    """将数值限制在指定范围内"""
    return lo if n < lo else hi if n > hi else n


def _virtual_screen_bounds() -> tuple[int, int, int, int]:
    """获取虚拟屏幕边界（支持多显示器）"""
    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79
    left = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
    top = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
    width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
    height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
    return left, top, left + width, top + height


def _high_contrast_color(r: int, g: int, b: int) -> tuple[str, str]:
    """根据背景色计算高对比度的文字颜色和边框颜色"""
    lum = _relative_luminance(r, g, b)
    if lum > 0.5:
        return "#111111", "#CCCCCC"
    else:
        return "#F2F2F2", "#333333"


class FloatingResult:
    """
    浮动结果窗口
    在鼠标附近显示取色结果，点击可复制HEX值
    """
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.withdraw()

        # 创建无边框顶级窗口
        self.win = tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.overrideredirect(True)  # 无边框
        self.win.attributes("-topmost", True)  # 置顶
        self.win.attributes("-alpha", 0.95)  # 半透明

        # 容器
        self.container = tk.Frame(self.win, padx=10, pady=10)
        self.container.grid(row=0, column=0, sticky="nsew")

        self.win.grid_columnconfigure(0, weight=1)
        self.win.grid_rowconfigure(0, weight=1)

        # 左侧颜色块画布
        self.swatch = tk.Canvas(self.container, width=46, height=46, highlightthickness=0)
        self.swatch.grid(row=0, column=0, rowspan=2, sticky="w")
        self.swatch_rect = self.swatch.create_rectangle(0, 0, 46, 46, outline="")

        # 右侧文字框架（带边框以增强对比度）
        self.text_frame = tk.Frame(self.container, padx=8, pady=2)
        self.text_frame.grid(row=0, column=1, rowspan=2, sticky="nsew")

        self.title_var = tk.StringVar(value="")
        self.sub_var = tk.StringVar(value="")

        # 颜色名称标签
        self.title = tk.Label(
            self.text_frame,
            textvariable=self.title_var,
            font=("Microsoft YaHei UI", 12, "bold")
        )
        self.title.pack(anchor="w")

        # HEX/RGB值标签
        self.sub = tk.Label(
            self.text_frame,
            textvariable=self.sub_var,
            font=("Consolas", 10)
        )
        self.sub.pack(anchor="w")

        # 点击复制HEX到剪贴板
        self.win.bind("<Button-1>", self._copy_hex)
        self.container.bind("<Button-1>", self._copy_hex)
        self.title.bind("<Button-1>", self._copy_hex)
        self.sub.bind("<Button-1>", self._copy_hex)
        self.swatch.bind("<Button-1>", self._copy_hex)

        self._last_hex: str | None = None
        self._hide_job: str | None = None

    def _copy_hex(self, _evt=None) -> None:
        """将HEX复制到剪贴板"""
        if not self._last_hex:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(self._last_hex)
            self.sub_var.set(f"{self.sub_var.get()}  (copied)")
            self._schedule_hide(1200)
        except Exception:
            pass

    def _schedule_hide(self, ms: int) -> None:
        """延迟隐藏窗口"""
        if self._hide_job is not None:
            try:
                self.win.after_cancel(self._hide_job)
            except Exception:
                pass
        self._hide_job = self.win.after(ms, self.hide)

    def show(self, x: int, y: int, name: str, r: int, g: int, b: int) -> None:
        """在指定位置显示取色结果"""
        hx = rgb_to_hex(r, g, b)
        self._last_hex = hx

        self.title_var.set(name)
        self.sub_var.set(f"{hx}   RGB({r}, {g}, {b})")

        # 更新颜色块
        self.swatch.itemconfig(self.swatch_rect, fill=hx)

        # 计算高对比度颜色
        text_fg, outline_fg = _high_contrast_color(r, g, b)

        # 设置背景为取色结果，文字使用高对比度颜色
        self.win.configure(background=hx)
        self.container.configure(background=hx)
        self.text_frame.configure(background=hx, highlightbackground=outline_fg, highlightcolor=outline_fg, highlightthickness=1)
        self.title.configure(background=hx, foreground=text_fg)
        self.sub.configure(background=hx, foreground=text_fg)

        # Position near mouse, offset to avoid covering
        # 偏移一点位置，避免遮挡鼠标
        offset_x, offset_y = 16, 20
        px = x + offset_x
        py = y + offset_y

        # 确保窗口在屏幕范围内（支持多显示器）
        self.win.update_idletasks()
        w = self.win.winfo_reqwidth()
        h = self.win.winfo_reqheight()
        left, top, right, bottom = _virtual_screen_bounds()
        px = _clamp(px, left, right - w)
        py = _clamp(py, top, bottom - h)

        self.win.geometry(f"+{px}+{py}")
        self.win.deiconify()
        self.win.lift()
        self._schedule_hide(2500)  # 2.5秒后自动隐藏

    def hide(self) -> None:
        """隐藏浮动窗口"""
        try:
            self.win.withdraw()
        except Exception:
            pass


class TrayController:
    """
    系统托盘控制器
    管理托盘图标和右键菜单
    """
    def __init__(
        self,
        root: tk.Tk,
        on_show_help,
        on_change_hotkey,
        on_toggle_autostart,
    ) -> None:
        self.root = root
        self.icon = None
        self.thread = None
        self.on_show_help = on_show_help
        self.on_change_hotkey = on_change_hotkey
        self.on_toggle_autostart = on_toggle_autostart

    def _create_icon_image(self):
        """创建托盘图标图片（蓝色圆角矩形+黄色色块+白色中心）"""
        if Image is None or ImageDraw is None:
            return None
        size = 64
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((6, 6, 58, 58), radius=14, fill=(37, 99, 235, 255))  # 蓝色外框
        draw.rounded_rectangle((16, 16, 48, 48), radius=8, fill=(255, 214, 10, 255))  # 黄色内框
        draw.rectangle((22, 22, 42, 42), fill=(255, 255, 255, 255))  # 白色中心（模拟取色）
        return image

    def _quit_app(self, _icon=None, _item=None) -> None:
        """退出应用程序"""
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass
        self.root.after(0, self.root.quit)

    def start(self) -> None:
        """启动系统托盘图标"""
        if pystray is None or Image is None or ImageDraw is None:
            return

        def _menu_call(fn):
            """将托盘菜单回调转发到Tk主线程"""
            return lambda icon, item: self.root.after(0, fn)

        # 创建托盘菜单项
        show_help_item = pystray.MenuItem("显示帮助", _menu_call(self.on_show_help))
        change_hotkey_item = pystray.MenuItem("更改热键", _menu_call(self.on_change_hotkey))
        toggle_autostart_item = pystray.MenuItem("切换自启动", _menu_call(self.on_toggle_autostart))
        quit_item = pystray.MenuItem("退出", self._quit_app)

        menu = pystray.Menu(
            show_help_item,
            change_hotkey_item,
            toggle_autostart_item,
            quit_item,
        )
        # 创建托盘图标（后台线程运行）
        self.icon = pystray.Icon("color_picker", self._create_icon_image(), "颜色选择器", menu)
        self.thread = threading.Thread(target=self.icon.run, daemon=True)
        self.thread.start()

    def stop(self) -> None:
        """停止系统托盘图标"""
        if self.icon is not None:
            try:
                self.icon.stop()
            except Exception:
                pass


def pick_color() -> tuple[int, int, int, int, int, str]:
    """
    执行取色操作
    :return: (x, y, r, g, b, name) - 坐标、RGB值、颜色名称
    """
    x, y = get_mouse_pos()
    r, g, b = get_pixel_rgb(x, y)
    name = nearest_color_name_zh(r, g, b, PALETTE)
    return x, y, r, g, b, name


def main() -> int:
    """应用程序入口"""
    _ensure_utf8_stdout()
    global PALETTE
    # 尝试加载自定义调色板，失败则使用默认
    try:
        json_path = _app_base_dir() / "color.json"
        PALETTE = load_palette_from_json(json_path)
    except Exception:
        PALETTE = DEFAULT_PALETTE

    # 创建Tk主窗口（隐藏）
    root = tk.Tk()
    root.title("Color Picker")
    root.withdraw()

    # 事件队列：键盘回调线程 -> Tk主线程（线程安全）
    q: "queue.Queue[tuple[int, int, int, int, int, str]]" = queue.Queue()
    ui = FloatingResult(root)

    current_hotkey = "ctrl+alt+c"
    tray: TrayController | None = None

    def on_hotkey() -> None:
        """热键回调：执行取色并放入队列"""
        try:
            q.put(pick_color())
        except Exception:
            pass

    def shutdown() -> None:
        """安全关闭应用程序"""
        try:
            if keyboard is not None:
                keyboard.unhook_all_hotkeys()
        except Exception:
            pass
        if tray is not None:
            try:
                tray.stop()
            except Exception:
                pass
        try:
            root.quit()
        except Exception:
            pass

    def on_show_help() -> None:
        """显示帮助信息"""
        messagebox.showinfo(
            "颜色选择器 帮助",
            "取色：按下热键。\n"
            "结果：鼠标附近显示浮动窗口。\n"
            "复制HEX：点击浮动窗口。\n\n"
            "右键托盘图标可查看帮助、更改热键、切换自启动、退出。\n"
        )

    def try_register_hotkey(hk: str) -> bool:
        """尝试注册热键"""
        nonlocal current_hotkey
        if keyboard is None:
            return False
        hk = (hk or "").strip().lower()
        if not hk:
            return False

        try:
            keyboard.remove_hotkey(current_hotkey)
        except Exception:
            pass

        try:
            keyboard.add_hotkey(hk, on_hotkey)
            current_hotkey = hk
            return True
        except Exception:
            # 注册失败，恢复原热键
            try:
                keyboard.add_hotkey(current_hotkey, on_hotkey)
            except Exception:
                pass
            return False

    def on_change_hotkey() -> None:
        """更改热键的回调"""
        try:
            new_hotkey = simpledialog.askstring(
                "Change Hotkey",
                f"Enter new hotkey (e.g. ctrl+alt+c), current: {current_hotkey}",
                initialvalue=current_hotkey,
            )
        except Exception:
            return
        if new_hotkey is None:
            return

        if not try_register_hotkey(new_hotkey):
            messagebox.showerror("错误", "无效的热键或已被占用，请尝试其他热键。")
            return
        messagebox.showinfo("成功", f"热键已更新为：{current_hotkey}")

    def on_toggle_autostart() -> None:
        """切换自启动的回调"""
        enable = not _is_autostart_enabled()
        try:
            _set_autostart(enable)
        except Exception as e:
            messagebox.showerror("错误", f"无法更改自启动设置。\n\n{e}")
            return
        messagebox.showinfo("自启动", "已启用。" if enable else "已禁用。")

    tray = TrayController(root, on_show_help, on_change_hotkey, on_toggle_autostart)

    def pump() -> None:
        """从队列中取出取色结果并显示（事件循环）"""
        try:
            while True:
                x, y, r, g, b, name = q.get_nowait()
                ui.show(x, y, name, r, g, b)
        except queue.Empty:
            pass
        root.after(33, pump)

    pump()
    tray.start()

    if keyboard is None:
        messagebox.showerror("缺少依赖", "需要 keyboard 模块。\n请安装 keyboard 或以管理员身份运行。")

    try:
        root.mainloop()
    finally:
        if tray is not None:
            tray.stop()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(0)
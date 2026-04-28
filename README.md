## 颜色识别工具（鼠标取色 + 中文颜色名）

### 功能

- 按下指定快捷键，识别鼠标当前位置的颜色（RGB / HEX）
- 用中文显示接近的颜色名（来自 `color.json` 颜色表）
- 结果以 **置顶悬浮窗** 展示（带实色预览），不再在命令行打印
- 点击悬浮窗可 **复制 HEX**
- 启动后常驻 **系统托盘**，可在托盘右键选择 **退出**
- 托盘右键菜单还包含：`显示说明`、`修改快捷键`、`开机自启（切换）`

### 环境

- Windows 10/11
- Python 3.10+（建议）

### 安装依赖

在 PowerShell 里进入本目录后执行：

```bash
pip install keyboard
```

### 运行

```bash
python main.py
```

### 使用

- 默认快捷键：`Ctrl + Alt + C`
- 可以在 **托盘图标右键 -> 退出**

按下快捷键后，会在鼠标附近弹出悬浮窗，显示例如：

`蓝色 / #0000FF / RGB(0, 0, 255)`

### 不显示黑色命令行窗口（可选）

如果你希望像小工具一样运行（不弹出黑窗口），可以用：

```bash
pythonw main.py
```

### 打包成可直接运行的 exe

在本目录打开 PowerShell，执行：

```powershell
.\build.ps1
```

打包完成后，生成的文件在：

- `dist\ColorPicker.exe`

说明：

- 打包时已包含 `color.json`
- 默认 **不显示控制台窗口**（`--noconsole`）

### 修改快捷键

打开 `main.py`，修改 `hotkey = "ctrl+alt+c"` 为你想要的组合键即可，例如：

- `hotkey = "ctrl+shift+c"`
- `hotkey = "alt+c"`

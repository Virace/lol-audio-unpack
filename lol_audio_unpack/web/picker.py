"""目录选择器在独立的主线程运行，以便释放图形环境。"""

import sys
from tkinter import Tk, filedialog

root = Tk()
try:
    root.withdraw()
    root.attributes("-topmost", True)
    path = filedialog.askdirectory(parent=root, title="选择本地目录")
    sys.stdout.buffer.write(path.encode("utf-8"))
finally:
    root.destroy()

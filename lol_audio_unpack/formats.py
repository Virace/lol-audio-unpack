"""命令行、工作台与应用层共用的交付选项，解析参数时不用加载音频库。"""

EXPORT_FORMATS = ("wem", "wav", "both")
SAMPLE_FORMATS = ("pcm16", "pcm24", "pcm32", "float", "auto")
DEFAULT_SAMPLE_FORMAT = "pcm16"

"""服务和离线工作台安装器共用的兼容范围。读取这些常量不加载业务模块。"""

API_MAJOR = 1
# Web 1.2.0 要求 API 1.3。浏览器下载扩展可选，本机仍按 describe 声明任务交付。
API_MINOR = 3
RESOURCE_FORMAT = 1

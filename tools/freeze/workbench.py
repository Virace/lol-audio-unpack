"""便携版工作台入口。解码子进程须在启动本机服务前接管启动。"""

if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    from lol_audio_unpack.web.__main__ import main

    raise SystemExit(main())

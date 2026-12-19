"""便携版命令行入口。解码子进程须在解析用户参数前接管启动。"""

if __name__ == "__main__":
    from multiprocessing import freeze_support

    freeze_support()
    from lol_audio_unpack.__main__ import main

    raise SystemExit(main())

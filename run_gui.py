# -*- coding: utf-8 -*-
"""桌面入口：python run_gui.py [--smoke-test]"""
import sys

from bidagent.gui import main

if __name__ == "__main__":
    main(smoke_test="--smoke-test" in sys.argv)

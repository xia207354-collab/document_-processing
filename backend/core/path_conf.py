#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import sys
from pathlib import Path

if getattr(sys, "frozen", False):
    BasePath = Path(sys.executable).resolve().parent
else:
    BasePath = Path(__file__).resolve().parent.parent

EnvFilePath = BasePath / ".env"

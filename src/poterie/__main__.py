"""python -m poterie で CLI を起動する。包まれたアプリは、この形でコアを立てる。"""

import sys

from poterie.cli import main

sys.exit(main())

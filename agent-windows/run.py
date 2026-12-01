"""개발용 실행과 Nuitka 빌드의 진입점: python run.py"""

import sys

from catchteacher_agent.main import main

if __name__ == "__main__":
    sys.exit(main())

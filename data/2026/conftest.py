"""The suites must not start failing on their own once the campaign closes."""

import os

os.environ['PASS_SPORT_IS_CLOSED'] = 'no'

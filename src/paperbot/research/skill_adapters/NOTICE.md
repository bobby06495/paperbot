# Third-party notice

Parts of `timemachine.py`, `risk_check.py`, `scanner_setups.py` and `budget.py` in this
folder are adapted from **day-trader-skill** (https://github.com/Jakeschincariol/day-trader-skill,
commit 3d0f4ef6986f4984b7c6bd46f7ff4f87744c3abd), used under the MIT License:

```
MIT License

Copyright (c) 2026 Jake Schincariol

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

Changes: the methods were re-implemented as pure functions over Paperbot's IBKR bars
(no Yahoo, Stooq, SEC or Alpaca access, no files under `trader/`, no order tickets).
Nothing from `trader-broker`, `trader-news`, `trader-alerts`, `trader-analyst` or
`trader-pelosi` is included.

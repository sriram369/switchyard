# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/sriram369/switchyard/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                              |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|---------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/switchyard/accounting.py      |       89 |        1 |       20 |        1 |     98% |       154 |
| src/switchyard/app.py             |      221 |       10 |       32 |        3 |     95% |63-64, 87, 195-196, 288, 311-312, 440-441 |
| src/switchyard/auth.py            |       41 |        2 |       20 |        2 |     93% |    40, 56 |
| src/switchyard/cache.py           |       56 |        1 |       12 |        0 |     99% |        93 |
| src/switchyard/chunks.py          |      127 |        1 |       64 |        2 |     98% |115-\>98, 139 |
| src/switchyard/claims/decide.py   |      218 |        3 |      104 |        4 |     98% |184-\>181, 254, 289, 319 |
| src/switchyard/claims/extract.py  |      270 |        1 |      110 |        3 |     99% |307-\>309, 409-\>407, 492 |
| src/switchyard/claims/guard.py    |      244 |        4 |       68 |        1 |     98% |345-346, 362-\>358, 392-393 |
| src/switchyard/claims/offline.py  |       87 |        5 |       26 |        1 |     95% |97-98, 121-122, 162 |
| src/switchyard/claims/readback.py |      155 |        7 |       70 |        3 |     96% |176, 192, 195, 236-237, 252-253 |
| src/switchyard/claims/results.py  |      109 |        1 |       60 |        1 |     99% |       106 |
| src/switchyard/cli.py             |      130 |        4 |       32 |        2 |     96% |81-\>83, 107-109, 185 |
| src/switchyard/config.py          |      131 |        2 |       32 |        2 |     98% |   39, 210 |
| src/switchyard/engine.py          |      364 |        2 |       70 |        2 |     99% |  165, 564 |
| src/switchyard/keychain.py        |       48 |        4 |        8 |        0 |     93% |51-52, 60-61 |
| src/switchyard/limits.py          |       73 |        0 |       14 |        1 |     99% |  92-\>101 |
| src/switchyard/local.py           |      121 |        2 |       34 |        2 |     97% |  102, 193 |
| src/switchyard/prompt\_cache.py   |       39 |        0 |       24 |        1 |     98% |   70-\>67 |
| src/switchyard/providers/mock.py  |       52 |        9 |       18 |        0 |     79% |     70-78 |
| src/switchyard/resilience.py      |      103 |        8 |       20 |        2 |     92% |58-59, 138-139, 146-\>exit, 148-149, 165-166 |
| src/switchyard/router.py          |       53 |        4 |       20 |        4 |     89% |51, 59, 72, 89 |
| src/switchyard/start.py           |      337 |       44 |       88 |       12 |     87% |60-61, 89-93, 94-\>98, 99-101, 108-\>110, 121, 128, 143, 220-236, 282, 307, 309-\>312, 346, 382-384, 400-402, 437, 444-445, 472-473, 479, 485-\>481, 492-493, 511, 513 |
| src/switchyard/state.py           |      133 |        6 |       18 |        1 |     93% |89, 144-\>160, 240-244 |
| src/switchyard/telemetry.py       |       52 |       14 |        8 |        1 |     68% |     40-57 |
| **TOTAL**                         | **3955** |  **135** | **1130** |   **51** | **96%** |           |

13 files skipped due to complete coverage.


## Setup coverage badge

Below are examples of the badges you can use in your main branch `README` file.

### Direct image

[![Coverage badge](https://raw.githubusercontent.com/sriram369/switchyard/python-coverage-comment-action-data/badge.svg)](https://htmlpreview.github.io/?https://github.com/sriram369/switchyard/blob/python-coverage-comment-action-data/htmlcov/index.html)

This is the one to use if your repository is private or if you don't want to customize anything.

### [Shields.io](https://shields.io) Json Endpoint

[![Coverage badge](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/sriram369/switchyard/python-coverage-comment-action-data/endpoint.json)](https://htmlpreview.github.io/?https://github.com/sriram369/switchyard/blob/python-coverage-comment-action-data/htmlcov/index.html)

Using this one will allow you to [customize](https://shields.io/endpoint) the look of your badge.
It won't work with private repositories. It won't be refreshed more than once per five minutes.

### [Shields.io](https://shields.io) Dynamic Badge

[![Coverage badge](https://img.shields.io/badge/dynamic/json?color=brightgreen&label=coverage&query=%24.message&url=https%3A%2F%2Fraw.githubusercontent.com%2Fsriram369%2Fswitchyard%2Fpython-coverage-comment-action-data%2Fendpoint.json)](https://htmlpreview.github.io/?https://github.com/sriram369/switchyard/blob/python-coverage-comment-action-data/htmlcov/index.html)

This one will always be the same color. It won't work for private repos. I'm not even sure why we included it.

## What is that?

This branch is part of the
[python-coverage-comment-action](https://github.com/marketplace/actions/python-coverage-comment)
GitHub Action. All the files in this branch are automatically generated and may be
overwritten at any moment.
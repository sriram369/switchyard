# Repository Coverage

[Full report](https://htmlpreview.github.io/?https://github.com/sriram369/switchyard/blob/python-coverage-comment-action-data/htmlcov/index.html)

| Name                                       |    Stmts |     Miss |   Branch |   BrPart |   Cover |   Missing |
|------------------------------------------- | -------: | -------: | -------: | -------: | ------: | --------: |
| src/switchyard/accounting.py               |       56 |        1 |       10 |        1 |     97% |        91 |
| src/switchyard/app.py                      |      170 |       14 |       20 |        4 |     89% |48-49, 63, 70-73, 168-169, 219, 270-271, 315-316 |
| src/switchyard/auth.py                     |       41 |        3 |       20 |        3 |     90% |40, 46, 56 |
| src/switchyard/cache.py                    |       56 |        1 |       12 |        0 |     99% |        88 |
| src/switchyard/cli.py                      |       53 |        5 |       14 |        3 |     88% |44-\>46, 48-52, 70 |
| src/switchyard/config.py                   |      102 |        3 |       26 |        3 |     95% |35, 155, 161 |
| src/switchyard/engine.py                   |      174 |        2 |       32 |        1 |     99% |   83, 320 |
| src/switchyard/limits.py                   |       68 |        0 |       14 |        2 |     98% |89-\>98, 98-\>exit |
| src/switchyard/providers/mock.py           |       38 |        1 |       12 |        0 |     98% |        64 |
| src/switchyard/providers/openai\_compat.py |       48 |        0 |       10 |        2 |     97% |39-\>44, 84-\>exit |
| src/switchyard/resilience.py               |       96 |        6 |       18 |        1 |     94% |58-59, 138-139, 155-156 |
| src/switchyard/router.py                   |       53 |        7 |       20 |        5 |     81% |50, 56, 58, 71, 87-89 |
| src/switchyard/state.py                    |      127 |        6 |       16 |        1 |     92% |89, 132-\>142, 211-215 |
| src/switchyard/telemetry.py                |       52 |       16 |        8 |        2 |     63% |40-57, 93-94 |
| **TOTAL**                                  | **1245** |   **65** |  **254** |   **28** | **93%** |           |

5 files skipped due to complete coverage.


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
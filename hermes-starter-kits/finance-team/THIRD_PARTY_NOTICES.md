# Third-party notices

This kit's own files are MIT-licensed (see `LICENSE`). It doesn't bundle third-party software. The components below are **downloaded on your machine** when you follow `INSTALL.md`, and each keeps its own licence. Their licence files stay intact inside the images and packages that are downloaded.

## Hermes Agent

The base image, `nousresearch/hermes-agent` v0.23.5, by Nous Research, from https://github.com/NousResearch/hermes-agent. It's pulled from Docker Hub by digest and isn't modified: the kit adds a separate Python environment on top. The image contains its own third-party components, under their own licences.

```
MIT License

Copyright (c) 2025 Nous Research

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

## Python packages, installed from PyPI during the image build

The licences below are from each package's metadata, as installed on 2026-11-28. Full texts ship inside each package (`*.dist-info`).

| Package | Version | Licence |
|---|---|---|
| openpyxl | 3.1.5 | MIT |
| et_xmlfile | 2.0.0 | MIT |
| matplotlib | 3.11.2 | Matplotlib License (based on the PSF license) |
| numpy | 2.5.5 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| pillow | 13.0.0 | MIT-CMU |
| contourpy | 1.4.0 | BSD-3-Clause |
| cycler | 0.12.1 | BSD |
| fonttools | 4.69.1 | MIT |
| kiwisolver | 1.5.1 | BSD |
| packaging | 26.4 | Apache-2.0 OR BSD-2-Clause |
| pyparsing | 3.3.3 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| tzdata | 2026.6 | Apache-2.0 |

## Installed by the setup steps, not redistributed

- **Ubuntu 24.04 LTS:** from Microsoft's WSL distribution catalog. Ubuntu is a trademark of Canonical Ltd.
- **Docker Engine:** from Docker's official apt repository; Apache-2.0 licence. Docker is a trademark of Docker, Inc.

## Services

The Claude API is a paid Anthropic service, used under your own Anthropic account and its terms. Claude is a trademark of Anthropic.

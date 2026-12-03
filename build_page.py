"""Embed data.json into the page: python3 build_page.py data.json template.html index.html"""
import sys
data = open(sys.argv[1]).read().replace("</", "<\\/")
open(sys.argv[3], "w").write(open(sys.argv[2]).read().replace("__DATA__", data))

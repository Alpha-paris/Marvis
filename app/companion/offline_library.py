"""Marvis's offline library: free, legal knowledge kept on the NEURO drive and searched in a blink.

Content comes as Kiwix ZIM files (Wikipedia, Wikibooks, Stack Exchange...). Each ZIM carries its own
full-text index, so a question is answered by reading 2-3 short passages, not by loading anything big into memory.
Downloads run in the background, resume after a stop, and never block a conversation.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from .settings import PROJECT_ROOT, config

LIB = Path(__import__("os").environ.get("AI_GLASSES_LIBRARY") or PROJECT_ROOT / "library")
CATALOG = "https://library.kiwix.org/catalog/v2/entries?count=5&name={name}"
# In the order they are fetched. "name" is the Kiwix book name; "fallback" is used if the catalog can't be read.
# In the order they are fetched (Kiwix book name, label, folder). The newest dated file is found automatically.
SOURCES = [
    {"name": "wikipedia_en_all_nopic", "label": "Wikipedia", "fallback": "https://download.kiwix.org/zim/wikipedia/wikipedia_en_all_nopic_2026-01.zim"},
    {"name": "wikipedia_en_mathematics_nopic", "label": "Wikipedia: Mathematics", "fallback": "https://download.kiwix.org/zim/wikipedia/wikipedia_en_mathematics_nopic_2026-01.zim"},
    {"name": "wikipedia_en_physics_nopic", "label": "Wikipedia: Physics", "fallback": "https://download.kiwix.org/zim/wikipedia/wikipedia_en_physics_nopic_2026-01.zim"},
    {"name": "math.stackexchange.com_en_all", "label": "Math Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/math.stackexchange.com_en_all_2026-01.zim"},
    {"name": "physics.stackexchange.com_en_all", "label": "Physics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/physics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "mathoverflow.net_en_all", "label": "MathOverflow (research maths)", "fallback": "https://download.kiwix.org/zim/stack_exchange/mathoverflow.net_en_all_2026-01.zim"},
    {"name": "libretexts.org_en_math", "label": "LibreTexts Mathematics", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_math_2026-01.zim"},
    {"name": "libretexts.org_en_phys", "label": "LibreTexts Physics", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_phys_2026-01.zim"},
    {"name": "libretexts.org_en_stats", "label": "LibreTexts Statistics", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_stats_2026-01.zim"},
    {"name": "stats.stackexchange.com_en_all", "label": "Cross Validated (statistics)", "fallback": "https://download.kiwix.org/zim/stack_exchange/stats.stackexchange.com_en_all_2026-01.zim"},
    {"name": "astronomy.stackexchange.com_en_all", "label": "Astronomy Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/astronomy.stackexchange.com_en_all_2026-01.zim"},
    {"name": "hsm.stackexchange.com_en_all", "label": "History of Science and Maths", "fallback": "https://download.kiwix.org/zim/stack_exchange/hsm.stackexchange.com_en_all_2026-01.zim"},
    {"name": "proofassistants.stackexchange.com_en_all", "label": "Proof Assistants (Lean, Coq)", "fallback": "https://download.kiwix.org/zim/stack_exchange/proofassistants.stackexchange.com_en_all_2026-01.zim"},
    {"name": "matheducators.stackexchange.com_en_all", "label": "Mathematics Educators", "fallback": "https://download.kiwix.org/zim/stack_exchange/matheducators.stackexchange.com_en_all_2026-01.zim"},
    {"name": "scicomp.stackexchange.com_en_all", "label": "Computational Science", "fallback": "https://download.kiwix.org/zim/stack_exchange/scicomp.stackexchange.com_en_all_2026-01.zim"},
    {"name": "or.stackexchange.com_en_all", "label": "Operations Research", "fallback": "https://download.kiwix.org/zim/stack_exchange/or.stackexchange.com_en_all_2026-01.zim"},
    {"name": "cstheory.stackexchange.com_en_all", "label": "Theoretical Computer Science", "fallback": "https://download.kiwix.org/zim/stack_exchange/cstheory.stackexchange.com_en_all_2026-01.zim"},
    {"name": "quant.stackexchange.com_en_all", "label": "Quantitative Finance", "fallback": "https://download.kiwix.org/zim/stack_exchange/quant.stackexchange.com_en_all_2026-01.zim"},
    {"name": "chemistry.stackexchange.com_en_all", "label": "Chemistry Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/chemistry.stackexchange.com_en_all_2026-01.zim"},
    {"name": "engineering.stackexchange.com_en_all", "label": "Engineering Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/engineering.stackexchange.com_en_all_2026-01.zim"},
    {"name": "earthscience.stackexchange.com_en_all", "label": "Earth Science Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/earthscience.stackexchange.com_en_all_2026-01.zim"},
    {"name": "proofwiki_en_all_maxi", "label": "ProofWiki (proofs)", "fallback": "https://download.kiwix.org/zim/other/proofwiki_en_all_maxi_2026-01.zim"},
    {"name": "wikibooks_en_all_nopic", "label": "Wikibooks", "fallback": "https://download.kiwix.org/zim/wikibooks/wikibooks_en_all_nopic_2026-01.zim"},
    {"name": "wikiversity_en_all_nopic", "label": "Wikiversity", "fallback": "https://download.kiwix.org/zim/wikiversity/wikiversity_en_all_nopic_2026-01.zim"},
    {"name": "libretexts.org_en_chem", "label": "LibreTexts Chemistry", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_chem_2026-01.zim"},
    {"name": "libretexts.org_en_eng", "label": "LibreTexts Engineering", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_eng_2026-01.zim"},
    {"name": "wiktionary_en_all_nopic", "label": "Wiktionary", "fallback": "https://download.kiwix.org/zim/wiktionary/wiktionary_en_all_nopic_2026-01.zim"},
    {"name": "wikivoyage_en_all_nopic", "label": "Wikivoyage", "fallback": "https://download.kiwix.org/zim/wikivoyage/wikivoyage_en_all_nopic_2026-01.zim"},
    {"name": "wikiquote_en_all_nopic", "label": "Wikiquote", "fallback": "https://download.kiwix.org/zim/wikiquote/wikiquote_en_all_nopic_2026-01.zim"},
    {"name": "superuser.com_en_all", "label": "Super User", "fallback": "https://download.kiwix.org/zim/stack_exchange/superuser.com_en_all_2026-01.zim"},
    {"name": "askubuntu.com_en_all", "label": "Ask Ubuntu", "fallback": "https://download.kiwix.org/zim/stack_exchange/askubuntu.com_en_all_2026-01.zim"},
    {"name": "apple.stackexchange.com_en_all", "label": "Ask Different (Apple)", "fallback": "https://download.kiwix.org/zim/stack_exchange/apple.stackexchange.com_en_all_2026-01.zim"},
    {"name": "english.stackexchange.com_en_all", "label": "English Language Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/english.stackexchange.com_en_all_2026-01.zim"},
    {"name": "cooking.stackexchange.com_en_all", "label": "Seasoned Advice (cooking)", "fallback": "https://download.kiwix.org/zim/stack_exchange/cooking.stackexchange.com_en_all_2026-01.zim"},
    {"name": "diy.stackexchange.com_en_all", "label": "Home Improvement Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/diy.stackexchange.com_en_all_2026-01.zim"},
    {"name": "electronics.stackexchange.com_en_all", "label": "Electronics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/electronics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "datascience.stackexchange.com_en_all", "label": "Data Science Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/datascience.stackexchange.com_en_all_2026-01.zim"},
    {"name": "ai.stackexchange.com_en_all", "label": "AI Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/ai.stackexchange.com_en_all_2026-01.zim"},
    {"name": "stackoverflow.com_en_all", "label": "Stack Overflow", "fallback": "https://download.kiwix.org/zim/stack_exchange/stackoverflow.com_en_all_2026-01.zim"},
    {"name": "ifixit_en_all", "label": "iFixit repair guides", "fallback": "https://download.kiwix.org/zim/ifixit/ifixit_en_all_2026-01.zim"},
    {"name": "gutenberg_en_all", "label": "Project Gutenberg books", "fallback": "https://download.kiwix.org/zim/gutenberg/gutenberg_en_all_2026-01.zim"},
    {"name": "wikisource_en_all_nopic", "label": "Wikisource (public-domain texts)", "fallback": "https://download.kiwix.org/zim/wikisource/wikisource_en_all_nopic_2026-01.zim"},
    {"name": "wikinews_en_all_nopic", "label": "Wikinews", "fallback": "https://download.kiwix.org/zim/wikinews/wikinews_en_all_nopic_2026-01.zim"},
    {"name": "wikispecies_en_all_nopic", "label": "Wikispecies", "fallback": "https://download.kiwix.org/zim/wikispecies/wikispecies_en_all_nopic_2026-01.zim"},
    {"name": "wikihow_en_all_nopic", "label": "wikiHow", "fallback": "https://download.kiwix.org/zim/wikihow/wikihow_en_all_nopic_2026-01.zim"},
    {"name": "mdwiki_en_all_nopic", "label": "MDWiki (medicine)", "fallback": "https://download.kiwix.org/zim/other/mdwiki_en_all_nopic_2026-01.zim"},
    {"name": "libretexts.org_en_bio", "label": "LibreTexts Biology", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_bio_2026-01.zim"},
    {"name": "libretexts.org_en_med", "label": "LibreTexts Medicine", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_med_2026-01.zim"},
    {"name": "libretexts.org_en_socialsci", "label": "LibreTexts Social Sciences", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_socialsci_2026-01.zim"},
    {"name": "libretexts.org_en_human", "label": "LibreTexts Humanities", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_human_2026-01.zim"},
    {"name": "libretexts.org_en_biz", "label": "LibreTexts Business", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_biz_2026-01.zim"},
    {"name": "libretexts.org_en_workforce", "label": "LibreTexts Workforce", "fallback": "https://download.kiwix.org/zim/libretexts/libretexts.org_en_workforce_2026-01.zim"},
    {"name": "freecodecamp_en_all", "label": "freeCodeCamp", "fallback": "https://download.kiwix.org/zim/freecodecamp/freecodecamp_en_all_2026-01.zim"},
    {"name": "devdocs_en_python", "label": "Python docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_python_2026-01.zim"},
    {"name": "devdocs_en_javascript", "label": "JavaScript docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_javascript_2026-01.zim"},
    {"name": "devdocs_en_c", "label": "C docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_c_2026-01.zim"},
    {"name": "devdocs_en_bash", "label": "Bash docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_bash_2026-01.zim"},
    {"name": "devdocs_en_git", "label": "Git docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_git_2026-01.zim"},
    {"name": "3dprinting.stackexchange.com_en_all", "label": "3Dprinting Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/3dprinting.stackexchange.com_en_all_2026-01.zim"},
    {"name": "drones.stackexchange.com_en_all", "label": "Drones Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/drones.stackexchange.com_en_all_2026-01.zim"},
    {"name": "robotics.stackexchange.com_en_all", "label": "Robotics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/robotics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "arduino.stackexchange.com_en_all", "label": "Arduino Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/arduino.stackexchange.com_en_all_2026-01.zim"},
    {"name": "raspberrypi.stackexchange.com_en_all", "label": "Raspberrypi Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/raspberrypi.stackexchange.com_en_all_2026-01.zim"},
    {"name": "mechanics.stackexchange.com_en_all", "label": "Mechanics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/mechanics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "biology.stackexchange.com_en_all", "label": "Biology Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/biology.stackexchange.com_en_all_2026-01.zim"},
    {"name": "medicalsciences.stackexchange.com_en_all", "label": "Medicalsciences Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/medicalsciences.stackexchange.com_en_all_2026-01.zim"},
    {"name": "fitness.stackexchange.com_en_all", "label": "Fitness Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/fitness.stackexchange.com_en_all_2026-01.zim"},
    {"name": "gardening.stackexchange.com_en_all", "label": "Gardening Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/gardening.stackexchange.com_en_all_2026-01.zim"},
    {"name": "history.stackexchange.com_en_all", "label": "History Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/history.stackexchange.com_en_all_2026-01.zim"},
    {"name": "philosophy.stackexchange.com_en_all", "label": "Philosophy Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/philosophy.stackexchange.com_en_all_2026-01.zim"},
    {"name": "law.stackexchange.com_en_all", "label": "Law Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/law.stackexchange.com_en_all_2026-01.zim"},
    {"name": "money.stackexchange.com_en_all", "label": "Money Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/money.stackexchange.com_en_all_2026-01.zim"},
    {"name": "workplace.stackexchange.com_en_all", "label": "Workplace Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/workplace.stackexchange.com_en_all_2026-01.zim"},
    {"name": "academia.stackexchange.com_en_all", "label": "Academia Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/academia.stackexchange.com_en_all_2026-01.zim"},
    {"name": "travel.stackexchange.com_en_all", "label": "Travel Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/travel.stackexchange.com_en_all_2026-01.zim"},
    {"name": "softwareengineering.stackexchange.com_en_all", "label": "Softwareengineering Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/softwareengineering.stackexchange.com_en_all_2026-01.zim"},
    {"name": "codereview.stackexchange.com_en_all", "label": "Codereview Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/codereview.stackexchange.com_en_all_2026-01.zim"},
    {"name": "cs.stackexchange.com_en_all", "label": "Cs Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/cs.stackexchange.com_en_all_2026-01.zim"},
    {"name": "security.stackexchange.com_en_all", "label": "Security Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/security.stackexchange.com_en_all_2026-01.zim"},
    {"name": "serverfault.stackexchange.com_en_all", "label": "Serverfault Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/serverfault.stackexchange.com_en_all_2026-01.zim"},
    {"name": "unix.stackexchange.com_en_all", "label": "Unix Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/unix.stackexchange.com_en_all_2026-01.zim"},
    {"name": "ell.stackexchange.com_en_all", "label": "Ell Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/ell.stackexchange.com_en_all_2026-01.zim"},
    {"name": "linguistics.stackexchange.com_en_all", "label": "Linguistics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/linguistics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "french.stackexchange.com_en_all", "label": "French Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/french.stackexchange.com_en_all_2026-01.zim"},
    {"name": "spanish.stackexchange.com_en_all", "label": "Spanish Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/spanish.stackexchange.com_en_all_2026-01.zim"},
    {"name": "chinese.stackexchange.com_en_all", "label": "Chinese Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/chinese.stackexchange.com_en_all_2026-01.zim"},
    {"name": "arabic.stackexchange.com_en_all", "label": "Arabic Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/arabic.stackexchange.com_en_all_2026-01.zim"},
    {"name": "photo.stackexchange.com_en_all", "label": "Photo Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/photo.stackexchange.com_en_all_2026-01.zim"},
    {"name": "music.stackexchange.com_en_all", "label": "Music Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/music.stackexchange.com_en_all_2026-01.zim"},
    {"name": "movies.stackexchange.com_en_all", "label": "Movies Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/movies.stackexchange.com_en_all_2026-01.zim"},
    {"name": "scifi.stackexchange.com_en_all", "label": "Scifi Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/scifi.stackexchange.com_en_all_2026-01.zim"},
    {"name": "worldbuilding.stackexchange.com_en_all", "label": "Worldbuilding Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/worldbuilding.stackexchange.com_en_all_2026-01.zim"},
    {"name": "gaming.stackexchange.com_en_all", "label": "Gaming Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/gaming.stackexchange.com_en_all_2026-01.zim"},
    {"name": "parenting.stackexchange.com_en_all", "label": "Parenting Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/parenting.stackexchange.com_en_all_2026-01.zim"},
    {"name": "pets.stackexchange.com_en_all", "label": "Pets Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/pets.stackexchange.com_en_all_2026-01.zim"},
    {"name": "outdoors.stackexchange.com_en_all", "label": "Outdoors Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/outdoors.stackexchange.com_en_all_2026-01.zim"},
    {"name": "sports.stackexchange.com_en_all", "label": "Sports Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/sports.stackexchange.com_en_all_2026-01.zim"},
    {"name": "bicycles.stackexchange.com_en_all", "label": "Bicycles Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/bicycles.stackexchange.com_en_all_2026-01.zim"},
    {"name": "economics.stackexchange.com_en_all", "label": "Economics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/economics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "politics.stackexchange.com_en_all", "label": "Politics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/politics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "bioinformatics.stackexchange.com_en_all", "label": "Bioinformatics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/bioinformatics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "computergraphics.stackexchange.com_en_all", "label": "Computergraphics Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/computergraphics.stackexchange.com_en_all_2026-01.zim"},
    {"name": "gamedev.stackexchange.com_en_all", "label": "Gamedev Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/gamedev.stackexchange.com_en_all_2026-01.zim"},
    {"name": "networkengineering.stackexchange.com_en_all", "label": "Networkengineering Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/networkengineering.stackexchange.com_en_all_2026-01.zim"},
    {"name": "dba.stackexchange.com_en_all", "label": "Dba Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/dba.stackexchange.com_en_all_2026-01.zim"},
    {"name": "webapps.stackexchange.com_en_all", "label": "Webapps Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/webapps.stackexchange.com_en_all_2026-01.zim"},
    {"name": "webmasters.stackexchange.com_en_all", "label": "Webmasters Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/webmasters.stackexchange.com_en_all_2026-01.zim"},
    {"name": "ux.stackexchange.com_en_all", "label": "Ux Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/ux.stackexchange.com_en_all_2026-01.zim"},
    {"name": "graphicdesign.stackexchange.com_en_all", "label": "Graphicdesign Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/graphicdesign.stackexchange.com_en_all_2026-01.zim"},
    {"name": "wikipedia_en_simple_all_nopic", "label": "Simple English Wikipedia", "fallback": "https://download.kiwix.org/zim/wikipedia/wikipedia_en_simple_all_nopic_2026-01.zim"},
    {"name": "devdocs_en_python~3.12", "label": "Python~3.12 docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_python~3.12_2026-01.zim"},
    {"name": "devdocs_en_rust", "label": "Rust docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_rust_2026-01.zim"},
    {"name": "devdocs_en_go", "label": "Go docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_go_2026-01.zim"},
    {"name": "devdocs_en_cpp", "label": "Cpp docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_cpp_2026-01.zim"},
    {"name": "devdocs_en_typescript", "label": "Typescript docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_typescript_2026-01.zim"},
    {"name": "devdocs_en_react", "label": "React docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_react_2026-01.zim"},
    {"name": "devdocs_en_node", "label": "Node docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_node_2026-01.zim"},
    {"name": "devdocs_en_docker", "label": "Docker docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_docker_2026-01.zim"},
    {"name": "devdocs_en_kubernetes", "label": "Kubernetes docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_kubernetes_2026-01.zim"},
    {"name": "devdocs_en_postgresql", "label": "Postgresql docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_postgresql_2026-01.zim"},
    {"name": "devdocs_en_sqlite", "label": "Sqlite docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_sqlite_2026-01.zim"},
    {"name": "devdocs_en_html", "label": "Html docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_html_2026-01.zim"},
    {"name": "devdocs_en_css", "label": "Css docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_css_2026-01.zim"},
    {"name": "devdocs_en_dom", "label": "Dom docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_dom_2026-01.zim"},
    {"name": "devdocs_en_numpy", "label": "Numpy docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_numpy_2026-01.zim"},
    {"name": "devdocs_en_pandas", "label": "Pandas docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_pandas_2026-01.zim"},
    {"name": "devdocs_en_pytorch", "label": "Pytorch docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_pytorch_2026-01.zim"},
    {"name": "devdocs_en_tensorflow", "label": "Tensorflow docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_tensorflow_2026-01.zim"},
    {"name": "devdocs_en_scikit_learn", "label": "Scikit Learn docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_scikit_learn_2026-01.zim"},
    {"name": "devdocs_en_django", "label": "Django docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_django_2026-01.zim"},
    {"name": "devdocs_en_flask", "label": "Flask docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_flask_2026-01.zim"},
    {"name": "devdocs_en_fastapi", "label": "Fastapi docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_fastapi_2026-01.zim"},
    {"name": "devdocs_en_matplotlib", "label": "Matplotlib docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_matplotlib_2026-01.zim"},
    {"name": "devdocs_en_opencv", "label": "Opencv docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_opencv_2026-01.zim"},
    {"name": "devdocs_en_arduino", "label": "Arduino docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_arduino_2026-01.zim"},
    {"name": "devdocs_en_linux", "label": "Linux docs", "fallback": "https://download.kiwix.org/zim/devdocs/devdocs_en_linux_2026-01.zim"},
    {"name": "tex.stackexchange.com_en_all", "label": "Tex Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/tex.stackexchange.com_en_all_2026-01.zim"},
    {"name": "mathematica.stackexchange.com_en_all", "label": "Mathematica Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/mathematica.stackexchange.com_en_all_2026-01.zim"},
    {"name": "blender.stackexchange.com_en_all", "label": "Blender Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/blender.stackexchange.com_en_all_2026-01.zim"},
    {"name": "emacs.stackexchange.com_en_all", "label": "Emacs Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/emacs.stackexchange.com_en_all_2026-01.zim"},
    {"name": "vi.stackexchange.com_en_all", "label": "Vi Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/vi.stackexchange.com_en_all_2026-01.zim"},
    {"name": "expressionengine.stackexchange.com_en_all", "label": "Expressionengine Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/expressionengine.stackexchange.com_en_all_2026-01.zim"},
    {"name": "magento.stackexchange.com_en_all", "label": "Magento Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/magento.stackexchange.com_en_all_2026-01.zim"},
    {"name": "salesforce.stackexchange.com_en_all", "label": "Salesforce Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/salesforce.stackexchange.com_en_all_2026-01.zim"},
    {"name": "sharepoint.stackexchange.com_en_all", "label": "Sharepoint Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/sharepoint.stackexchange.com_en_all_2026-01.zim"},
    {"name": "drupal.stackexchange.com_en_all", "label": "Drupal Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/drupal.stackexchange.com_en_all_2026-01.zim"},
    {"name": "wordpress.stackexchange.com_en_all", "label": "Wordpress Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/wordpress.stackexchange.com_en_all_2026-01.zim"},
    {"name": "android.stackexchange.com_en_all", "label": "Android Stack Exchange", "fallback": "https://download.kiwix.org/zim/stack_exchange/android.stackexchange.com_en_all_2026-01.zim"},
    {"name": "serverfault.com_en_all", "label": "Server Fault", "fallback": "https://download.kiwix.org/zim/stack_exchange/serverfault.com_en_all_2026-01.zim"},
    {"name": "vikidia_en_all_nopic", "label": "Vikidia (simple explanations)", "fallback": "https://download.kiwix.org/zim/vikidia/vikidia_en_all_nopic_2026-01.zim"},
    {"name": "wikem_en_all_maxi", "label": "WikEM (emergency medicine)", "fallback": "https://download.kiwix.org/zim/other/wikem_en_all_maxi_2026-01.zim"},
    {"name": "appropedia_en_all_maxi", "label": "Appropedia (sustainable tech)", "fallback": "https://download.kiwix.org/zim/other/appropedia_en_all_maxi_2026-01.zim"},
    {"name": "energypedia_en_all_maxi", "label": "Energypedia (solar & energy)", "fallback": "https://download.kiwix.org/zim/other/energypedia_en_all_maxi_2026-01.zim"},
    {"name": "openstreetmap-wiki_en_all_nopic", "label": "OpenStreetMap wiki", "fallback": "https://download.kiwix.org/zim/other/openstreetmap-wiki_en_all_nopic_2026-01.zim"},
    {"name": "explainxkcd_en_all_nopic", "label": "Explain xkcd", "fallback": "https://download.kiwix.org/zim/other/explainxkcd_en_all_nopic_2026-01.zim"},
    {"name": "rationalwiki_en_all_nopic", "label": "RationalWiki", "fallback": "https://download.kiwix.org/zim/other/rationalwiki_en_all_nopic_2026-01.zim"},
    {"name": "theworldfactbook_en_all", "label": "CIA World Factbook", "fallback": "https://download.kiwix.org/zim/other/theworldfactbook_en_all_2026-01.zim"},
]
STATE: dict[str, Any] = {"running": False, "current": "", "percent": 0.0, "mb_s": 0.0, "error": "", "ready": [],
                         "downloads": {}}
_lock = threading.Lock()
_archives: dict[str, Any] = {}


def _log(text: str) -> None:
    print(f"[library] {text}", flush=True)


# ------------------------------------------------------------------ setup
def _libzim() -> bool:
    try:
        import libzim  # noqa: F401
        return True
    except Exception:
        pass
    _log("installing the ZIM reader (libzim), once")
    import os
    import shutil
    uv = next((u for u in (shutil.which("uv"), os.path.expanduser("~/.local/bin/uv"), "/opt/homebrew/bin/uv",
                           "/usr/local/bin/uv") if u and os.path.exists(u)), None)
    if uv:                                            # this project's venvs are made with uv (no pip inside)
        r = subprocess.run([uv, "pip", "install", "--python", sys.executable, "libzim"],
                           capture_output=True, text=True, timeout=600)
    else:
        subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], capture_output=True, timeout=300)
        r = subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "libzim"],
                           capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        STATE["error"] = "could not install libzim: " + r.stderr[-200:]
        _log(STATE["error"])
        return False
    try:
        import importlib
        importlib.invalidate_caches()
        import libzim  # noqa: F401
        return True
    except Exception as exc:
        STATE["error"] = f"libzim: {exc}"
        return False


def _latest_url(source: dict[str, str]) -> str:
    """The newest file: read Kiwix's folder listing (names end in _YYYY-MM.zim), then the catalog, then the known file."""
    folder = source["fallback"].rsplit("/", 1)[0] + "/"
    try:
        with urllib.request.urlopen(urllib.request.Request(folder, headers={"User-Agent": "Marvis/1"}), timeout=30) as r:
            page = r.read().decode("utf-8", "replace")
        names = sorted(set(re.findall(re.escape(source["name"]) + r"_\d{4}-\d{2}\.zim", page)))
        if names:
            _log(f"newest {source['label']} file: {names[-1]}")
            return folder + names[-1]
        if page:
            _log(f"{source['label']}: not offered by Kiwix right now, skipped")
            return ""
    except Exception as exc:
        _log(f"folder listing not readable ({exc})")
    try:
        with urllib.request.urlopen(CATALOG.format(name=source["name"]), timeout=20) as r:
            feed = r.read().decode("utf-8", "replace")
        links = re.findall(r'href="(https?://[^"]+?\.zim)(?:\.meta4)?"', feed)
        if links:
            _log(f"catalog says {sorted(set(links))[-1]}")
            return sorted(set(links))[-1]
    except Exception as exc:
        _log(f"catalog not readable ({exc})")
    return source["fallback"]


def _download(url: str, target: Path) -> bool:
    part = target.with_suffix(".zim.part")
    have = part.stat().st_size if part.exists() else 0
    req = urllib.request.Request(url, headers={"User-Agent": "Marvis-offline-library/1",
                                               **({"Range": f"bytes={have}-"} if have else {})})
    with urllib.request.urlopen(req, timeout=60) as r:
        if have and r.status != 206:
            have = 0                                  # the server ignored the resume: start again
        total = have + int(r.headers.get("Content-Length") or 0)
        mode = "ab" if have else "wb"
        last_print, t0, got0 = 0.0, time.time(), have
        with open(part, mode) as f:
            while True:
                if not config().get("library_enabled", True):
                    _log("paused (library switched off)")
                    return False
                chunk = r.read(4 << 20)
                if not chunk:
                    break
                f.write(chunk)
                have += len(chunk)
                now = time.time()
                pct = round(100.0 * have / total, 1) if total else 0.0
                speed = round((have - got0) / 1e6 / max(0.1, now - t0), 1)
                STATE["downloads"][target.name] = {"percent": pct, "mb_s": speed, "gb": round(total / 1e9, 1)}
                STATE["percent"], STATE["mb_s"] = pct, speed
                if now - last_print > 120:
                    last_print = now
                    _log(f"{target.name}: {pct}% of {total / 1e9:.1f} GB · {speed} MB/s")
    if total and have < total:
        return False
    part.rename(target)
    STATE["downloads"].pop(target.name, None)
    return True


_claimed: set[str] = set()


def _used_gb() -> float:
    return sum(p.stat().st_size for p in LIB.rglob("*") if p.is_file()) / 1e9 if LIB.exists() else 0.0


def _next_source() -> dict[str, str] | None:
    with _lock:
        for source in SOURCES:
            if source["name"] in _claimed or list(LIB.glob(source["name"] + "_*.zim")):
                continue
            _claimed.add(source["name"])
            return source
    return None


def _fetch(source: dict[str, str]) -> None:
    import shutil
    url = _latest_url(source)
    if not url:
        return
    target = LIB / url.rsplit("/", 1)[-1]
    _log(f"downloading {source['label']} → {target.name}")
    for attempt in range(1, 1000):
        if not config().get("library_enabled", True):
            return
        free_gb = shutil.disk_usage(LIB).free / 1e9
        if free_gb < float(config().get("library_keep_free_gb", 80)) or _used_gb() > float(config().get("library_max_gb", 700)):
            _log(f"stopping {source['label']}: the drive keeps {free_gb:.0f} GB free as asked")
            return
        try:
            if _download(url, target):
                _log(f"{source['label']} ready")
                _archives.clear()
                return
        except Exception as exc:
            STATE["error"] = str(exc)[:200]
            if "404" in str(exc):
                url = _latest_url(source)
                if not url:
                    return
                target = LIB / url.rsplit("/", 1)[-1]
            _log(f"{source['label']} interrupted ({exc}); resuming in {min(300, 10 * attempt)} s")
            time.sleep(min(300, 10 * attempt))


def _worker() -> None:
    while (source := _next_source()) is not None:
        STATE["current"] = source["label"]
        _fetch(source)


def _work() -> None:
    with _lock:
        if STATE["running"]:
            return
        STATE["running"] = True
    try:
        LIB.mkdir(parents=True, exist_ok=True)
        if not _libzim():
            return
        workers = [threading.Thread(target=_worker, name=f"library-{n}", daemon=True)
                   for n in range(int(config().get("library_parallel", 3)))]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        STATE["current"] = ""
    finally:
        STATE["running"] = False
        STATE["ready"] = [p.name for p in ready_files()]


def start() -> None:
    if config().get("library_enabled", True):
        threading.Thread(target=_work, name="library", daemon=True).start()


def ready_files() -> list[Path]:
    return sorted(LIB.glob("*.zim")) if LIB.exists() else []


def status() -> dict[str, Any]:
    return {**STATE, "ready": [p.name for p in ready_files()]}


# ------------------------------------------------------------------ reading
def _open() -> list[tuple[str, Any]]:
    try:
        from libzim.reader import Archive
    except Exception:
        return []
    out = []
    for path in ready_files():
        if path.name not in _archives:
            try:
                _archives[path.name] = Archive(str(path))
            except Exception as exc:
                _log(f"cannot open {path.name}: {exc}")
                continue
        label = next((s["label"] for s in SOURCES if path.name.startswith(s["name"])), path.stem)
        out.append((label, _archives[path.name]))
    return out


_TAG = re.compile(r"<[^>]+>")
_DROP = re.compile(r"<(script|style|table|sup|figure|math)[^>]*>.*?</\1>", re.S | re.I)


def _paragraphs(raw: bytes) -> list[str]:
    text = _DROP.sub(" ", raw.decode("utf-8", "replace"))
    paras = re.findall(r"<p[^>]*>(.*?)</p>", text, re.S | re.I)
    out = []
    for p in paras:
        t = re.sub(r"\s+", " ", html.unescape(_TAG.sub("", p))).strip()
        t = re.sub(r"\[\d+\]", "", t)
        if len(t) > 60:
            out.append(t)
    return out


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]{3,}", text.lower())}


def lookup(question: str, limit_chars: int = 1100) -> dict[str, Any] | None:
    """The best 2-3 passages for this question from the offline library, or None."""
    books = _open()
    if not books:
        return None
    try:
        from libzim.search import Query, Searcher
    except Exception:
        return None
    t0 = time.perf_counter()
    q = re.sub(r"^(what|who|whose|where|when|why|how)\s+(is|are|was|were|does|do|did)\s+|^(explain|tell me about|define)\s+",
               "", question.strip().lower()).strip(" ?.!")
    want = _words(q)
    best: list[tuple[float, str, str, str]] = []

    def one(label: str, archive: Any) -> list[tuple[float, str, str, str]]:
        out = []
        try:
            found = Searcher(archive).search(Query().set_query(q))
            results = list((getattr(found, "get_results", None) or found.getResults)(0, 2))
        except Exception:
            return out
        for rank, path in enumerate(results):
            try:
                entry = archive.get_entry_by_path(path if isinstance(path, str) else path.path)
                title = entry.title
                paras = _paragraphs(bytes(entry.get_item().content))
            except Exception:
                continue
            if not paras:
                continue
            lead = paras[0]
            scored = sorted(paras[:40], key=lambda p: -len(want & _words(p)))
            pick = [lead] + [p for p in scored[:2] if p != lead]
            score = len(want & _words(title)) * 2 + len(want & _words(" ".join(pick))) - rank
            if label == "Wikipedia":
                score += 1                                  # the encyclopedia first when it is as good
            out.append((score, label, title, " ".join(pick)))
        return out

    # Every book is searched at the same time, with a time limit, so a big library never slows the answer.
    from concurrent.futures import ThreadPoolExecutor, wait
    pool = ThreadPoolExecutor(max_workers=min(12, len(books)))
    futures = [pool.submit(one, label, archive) for label, archive in books]
    done, _ = wait(futures, timeout=float(config().get("library_time_s", 0.7)))
    pool.shutdown(wait=False, cancel_futures=True)
    for f in done:
        try:
            best.extend(f.result())
        except Exception:
            pass
    if not best:
        return None
    best.sort(key=lambda x: -x[0])
    score, label, title, text = best[0]
    if score <= 0:
        return None
    text = text[:limit_chars]
    # A second view from a different book (an expert answer, a textbook...) when it is nearly as relevant:
    # two angles let him connect ideas instead of repeating one page.
    other = next((b for b in best[1:] if b[1] != label and b[0] >= max(1, 0.7 * score)), None)
    if other:
        text += f" || From {other[1]}, '{other[2]}': " + other[3][:600]
        label = f"{label} + {other[1]}"
    return {"title": title, "source": label, "text": text, "ms": int((time.perf_counter() - t0) * 1000)}


FACTUAL = re.compile(r"\b(what is|what are|what was|who is|who was|who were|explain|tell me about|define|meaning of|"
                     r"how does|how do|how to|how can i|history of|theory|law of|why is|why do|why does|"
                     r"difference between|recipe|fix|repair|error|solve|prove|derivative|integral)\b", re.I)

# Copyright (C) 2026 Aaron Phifer
# SPDX-License-Identifier: AGPL-3.0-only
from pathlib import Path
import ast
import html

here=Path(__file__).resolve().parent
core=(here/'core.py').read_text()
version=next(ast.literal_eval(node.value) for node in ast.parse(core).body
             if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='VERSION' for t in node.targets))
out=here/'dist'
out.mkdir(exist_ok=True)
header='''# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "numpy>=1.26,<3",
# ]
#
# [tool.orcaslicer.plugin]
# name = "FitFix"
# description = "Resize holes and pockets so magnets, heat-set inserts, nuts and screws fit. Print fit tests and send corrected copies to the plate."
# author = "Aaron Phifer"
# version = "@@FITFIX_VERSION@@"
# ///
'''
header=header.replace('@@FITFIX_VERSION@@',version)
license_text=(here/'LICENSE').read_text()
notice=(here/'NOTICE').read_text()
header+='\n'+''.join('# '+line+'\n' for line in (notice+'\n'+license_text).splitlines())
page=(here/'panel.html').read_text().replace('@@FITFIX_VERSION@@',version).replace('@@FITFIX_LICENSE@@',html.escape(license_text)).replace('<!--WORKFLOW_SCRIPT-->',(here/'workflow.js').read_text()).replace('<!--VIEWER_SCRIPT-->', '<script>\n'+(here/'viewer.js').read_text()+'\n</script>')
parts=[header,(here/'core.py').read_text(),(here/'io_mesh.py').read_text().replace('from core import VERSION',''),(here/'view_mesh.py').read_text(),(here/'send_model.py').read_text(),(here/'calibration.py').read_text().replace('from core import FitFixError, prepare_mesh, VERSION',''),
       '\nPAGE = '+repr(page)+'\n', (here/'plugin_adapter.py').read_text()]
source='\n\n'.join(parts)
ast.parse(source)
(out/'fitfix_any.py').write_text(source)
print(out/'fitfix_any.py')

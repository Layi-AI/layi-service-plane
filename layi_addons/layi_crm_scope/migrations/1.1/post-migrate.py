# SPDX-License-Identifier: LGPL-3.0-or-later
def migrate(cr, version):
    # New note projections start empty. Existing notes are never implicitly imported.
    cr.execute("SELECT 1")

"""Lógica de hooks compartida por TODAS las tools.

Nada de lo que vive acá pertenece a un adapter: los hooks de Cursor, los de Claude
y los CLIs de `core/setup/` importan de este paquete. Así ninguna tool depende del
layout de otra (la inversión de acoplamiento que sí tiene el digest, donde el hook
de Claude carga el de Cursor por `importlib`).
"""

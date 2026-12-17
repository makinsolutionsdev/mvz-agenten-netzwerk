"""Nachprüfung: Wird nur in der Kopie im Container als `tests/_b13/conftest.py` neben die unveränderten
Originaltests von B13 gelegt. Hebt die Obergrenze der Aufrufrate im Kern an (F24): Die Originaltests
stellen die Rate nur über `rl:config` hoch, das kappt der Kern seit B09-4 auf 5 Aufrufe/s.
Ändert keine Datei von B13 und keinen Produktivcode.
"""

from src.core import limits

limits.MAX_RATE = 100000.0
limits.MAX_BURST = 100000.0

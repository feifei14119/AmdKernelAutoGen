import sys
from backend import create
import os

model = create(os.environ.get("BACKEND","gpu"))
try:
    model.load(sys.argv[1])
    print(model.generate(' '.join(sys.argv[2:]) or 'The capital of France is', 48))
finally:
    model.close()

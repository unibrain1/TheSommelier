import os
import time

# Production sets TZ=America/Los_Angeles in both compose files. Some scripts
# use date.today() and others use the Pacific date, so on a UTC host (the CI
# runner) they disagree from 16:00 to 24:00 Pacific. The tests use the
# production time zone, so their dates agree with the scripts.
os.environ["TZ"] = "America/Los_Angeles"
time.tzset()

"""Inherited hard limits are installed before any candidate import or execution."""
import os
import resource
import sys

resource.setrlimit(resource.RLIMIT_CPU,(900,900))
resource.setrlimit(resource.RLIMIT_AS,(6*1024**3,6*1024**3))
resource.setrlimit(resource.RLIMIT_NPROC,(512,512))
resource.setrlimit(resource.RLIMIT_NOFILE,(512,512))
resource.setrlimit(resource.RLIMIT_FSIZE,(128*1024**2,128*1024**2))
os.execvp(sys.argv[1],sys.argv[1:])

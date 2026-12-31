import ctypes as C,errno,os,resource,socket
from pathlib import Path
ROOT=Path(__file__).resolve().parent
lib=C.CDLL('libseccomp.so.2',use_errno=True)
class ArgCmp(C.Structure):
 _fields_=[('arg',C.c_uint),('op',C.c_int),('datum_a',C.c_uint64),('datum_b',C.c_uint64)]
lib.seccomp_init.argtypes=[C.c_uint32];lib.seccomp_init.restype=C.c_void_p
lib.seccomp_release.argtypes=[C.c_void_p];lib.seccomp_release.restype=None
lib.seccomp_syscall_resolve_name.argtypes=[C.c_char_p];lib.seccomp_syscall_resolve_name.restype=C.c_int
lib.seccomp_rule_add_array.argtypes=[C.c_void_p,C.c_uint32,C.c_int,C.c_uint,C.POINTER(ArgCmp)];lib.seccomp_rule_add_array.restype=C.c_int
lib.seccomp_load.argtypes=[C.c_void_p];lib.seccomp_load.restype=C.c_int
libc=C.CDLL(None,use_errno=True);libc.prctl.restype=C.c_int
ALLOW=0x7fff0000;DENY=0x00050000|errno.EPERM;NOSYS=0x00050000|errno.ENOSYS
MASKED_EQ=7
# Required symbols must resolve in this x86_64 kernel ABI.
NET='socket socketpair connect bind listen accept accept4 sendto sendmsg sendmmsg recvfrom recvmsg recvmmsg shutdown getsockopt setsockopt getpeername getsockname'.split()
MUT='creat truncate ftruncate unlink unlinkat rename renameat renameat2 mkdir mkdirat rmdir link linkat symlink symlinkat mknod mknodat chmod fchmod fchmodat chown fchown lchown fchownat utime utimes utimensat futimesat setxattr lsetxattr fsetxattr removexattr lremovexattr fremovexattr'.split()
OTHER='fork vfork execveat io_uring_setup io_uring_enter io_uring_register ptrace process_vm_readv process_vm_writev pidfd_getfd setns unshare'.split()
def setup():
 try:
  resource.setrlimit(resource.RLIMIT_CORE,(0,0))
  resource.setrlimit(resource.RLIMIT_FSIZE,(8*1024*1024,8*1024*1024))
  resource.setrlimit(resource.RLIMIT_CPU,(10,10))
  resource.setrlimit(resource.RLIMIT_NOFILE,(128,128))
  ctx=lib.seccomp_init(ALLOW)
  if not ctx:raise RuntimeError()
  def rule(name,action=DENY,args=(),optional=False):
   nr=lib.seccomp_syscall_resolve_name(name.encode())
   if nr<0:
    if optional:return
    raise RuntimeError()
   a=(ArgCmp*len(args))(*args) if args else None
   if lib.seccomp_rule_add_array(ctx,action,nr,len(args),a)!=0:raise RuntimeError()
  for n in NET+OTHER:rule(n)
  # Native ABI excludes socketcall (legacy compat), but deny if resolvable.
  rule('socketcall',optional=True)
  rule('clone3',NOSYS)
  rule('clone',DENY,(ArgCmp(0,MASKED_EQ,0x10000,0),))
  # Disposable fixture filesystem access is enforced by child audit; no egress or new process.
  rule('openat2',NOSYS)
  if lib.seccomp_load(ctx)!=0:raise RuntimeError()
  lib.seccomp_release(ctx)
  if libc.prctl(21,0,0,0,0)!=2 or libc.prctl(39,0,0,0,0)!=1:raise RuntimeError()
  # Only kernel socket creation attempted (no connect, bind, DNS or traffic).
  try:
   s=socket.socket(socket.AF_INET,socket.SOCK_STREAM);s.close();raise RuntimeError()
  except OSError as e:
   if e.errno!=errno.EPERM:raise
  os.write(2,b'FX_KERNEL_SECCOMP_SOCKET_DENIED\n')
 except BaseException:
  os.write(2,b'FX_KERNEL_GUARD_HOLD\n');os._exit(97)

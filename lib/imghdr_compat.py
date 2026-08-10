"""
Python 3.13 / 3.14+ imghdr 相容性模組
當系統環境缺少原生 imghdr 時，自動注入 sys.modules['imghdr']
"""
import sys

def patch_imghdr():
    if 'imghdr' in sys.modules:
        return
        
    try:
        import imghdr
    except ImportError:
        import types
        
        module = types.ModuleType('imghdr')
        
        def what(file, h=None):
            if h is None:
                if isinstance(file, str):
                    try:
                        with open(file, 'rb') as f:
                            h = f.read(32)
                    except Exception:
                        return None
                elif hasattr(file, 'read'):
                    try:
                        loc = file.tell()
                        h = file.read(32)
                        file.seek(loc)
                    except Exception:
                        return None
                elif isinstance(file, bytes):
                    h = file[:32]
                    
            if not h or not isinstance(h, bytes):
                return None
                
            if h.startswith(b'\x89PNG\r\n\x1a\n'):
                return 'png'
            elif h.startswith(b'\xff\xd8'):
                return 'jpeg'
            elif h.startswith(b'GIF87a') or h.startswith(b'GIF89a'):
                return 'gif'
            elif h.startswith(b'BM'):
                return 'bmp'
            elif h.startswith(b'RIFF') and len(h) >= 12 and h[8:12] == b'WEBP':
                return 'webp'
            elif h.startswith(b'MM\x00*') or h.startswith(b'II*\x00'):
                return 'tiff'
            return None

        module.what = what
        sys.modules['imghdr'] = module

patch_imghdr()

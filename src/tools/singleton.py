import threading


class Singleton(object):
    _objs = {}
    _lock = threading.RLock()

    def __new__(cls, *args, **kwargs):
        cls_dict = cls._objs.get(cls)
        if cls_dict is not None:
            return cls_dict['obj']

        with Singleton._lock:
            cls_dict = cls._objs.get(cls)
            if cls_dict is not None:
                return cls_dict['obj']

            obj = object.__new__(cls)
            cls._objs[cls] = {'obj': obj, 'init': False}
            setattr(cls, '__init__', cls.decorate_init(cls.__init__))
            return obj

    @classmethod
    def decorate_init(cls, func):
        def init_wrap(*args, **kwargs):
            cls_dict = cls._objs[cls]
            if cls_dict['init']:
                return
            with Singleton._lock:
                if not cls_dict['init']:
                    func(*args, **kwargs)
                    cls_dict['init'] = True
            return

        return init_wrap

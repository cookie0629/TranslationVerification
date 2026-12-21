"""Small JVM class file writer. All class and method names are ASCII."""

from struct import pack


def u2(value):
    if not 0 <= value <= 65535:
        raise ValueError(f"JVM u2 limit exceeded ({value})")
    return pack(">H", value)


class ClassFile:
    def __init__(self, name):
        self.name = name
        self.constants = {}
        self.methods = []

    def intern(self, entry):
        return u2(self.constants.setdefault(entry, len(self.constants) + 1))

    def utf8(self, text):
        data = text.encode("ascii")
        return self.intern(b"\x01" + u2(len(data)) + data)

    def integer(self, value):
        return self.intern(b"\x03" + pack(">i", value))

    def clazz(self, name):
        return self.intern(b"\x07" + self.utf8(name))

    def string(self, text):
        return self.intern(b"\x08" + self.utf8(text))

    def method_ref(self, owner, name, descriptor):
        signature = self.intern(b"\x0c" + self.utf8(name) + self.utf8(descriptor))
        return self.intern(b"\x0a" + self.clazz(owner) + signature)

    def add_method(self, name, descriptor, code, stack, locals_count):
        if len(code) > 65535:
            raise ValueError(f"{name}: JVM method exceeds 65535 bytes")
        # No exception handlers or nested Code attributes.
        body = u2(stack) + u2(locals_count) + pack(">I", len(code)) + code + u2(0) + u2(0)
        attr = self.utf8("Code") + pack(">I", len(body)) + body
        self.methods.append(u2(0x0009) + self.utf8(name) + self.utf8(descriptor) + u2(1) + attr)

    def serialize(self):
        # Version 49 uses verifier type inference at control-flow joins.
        header = pack(">IHH", 0xCAFEBABE, 0, 49)
        flags_and_types = u2(0x0031) + self.clazz(self.name) + self.clazz("java/lang/Object")
        pool = u2(len(self.constants) + 1) + b"".join(self.constants)
        return (header + pool + flags_and_types + u2(0) + u2(0)
                + u2(len(self.methods)) + b"".join(self.methods) + u2(0))


class Code:
    """Branch offsets in JVM bytecode are relative to the opcode address."""

    def __init__(self):
        self.data = bytearray()
        self.labels = {}
        self.fixups = []

    def emit(self, opcode, operands=b""):
        self.data.append(opcode)
        self.data.extend(operands)

    def mark(self, label):
        self.labels[label] = len(self.data)

    def jump(self, label):
        self.fixups.append((len(self.data), label))
        self.emit(0xc8, bytes(4))  # goto_w

    def finish(self):
        for position, label in self.fixups:
            offset = self.labels[label] - position
            self.data[position + 1:position + 5] = pack(">i", offset)
        return bytes(self.data)

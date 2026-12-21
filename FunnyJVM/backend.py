"""Translate optimized HW4 basic blocks to JVM methods."""

from classfile import ClassFile, Code, u2

ARRAY = "ImmutableIntArray"
ARRAY_DESC = "LImmutableIntArray;"
INTEGER = "java/lang/Integer"
OBJECTS = "[Ljava/lang/Object;"
TYPES = {"int": "I", "int[]": ARRAY_DESC}
ARITHMETIC = {"+": 0x60, "-": 0x64, "*": 0x68, "/": 0x6c}
COMPARE = {"==": 0x9f, "!=": 0xa0, "<": 0xa1, ">=": 0xa2, ">": 0xa3, "<=": 0xa4}


def result_descriptor(types):
    if len(types) == 1:
        return TYPES[types[0]]
    return "[I" if all(t == "int" for t in types) else OBJECTS


def descriptor(function):
    params = "".join(TYPES[p["type"]] for p in function["params"])
    returns = result_descriptor([r["type"] for r in function["returns"]])
    return f"({params}){returns}"


class Method:
    def __init__(self, module, signatures, function):
        self.module = module
        self.signatures = signatures
        self.function = function
        self.code = Code()
        self.emit = self.code.emit
        self.slots = {}
        self.max_stack = 4  # tuple construction, with(), and exception construction
        if len(function["params"]) > 255:
            raise ValueError(f"{function['name']}: JVM allows at most 255 parameters")
        for item in function["params"] + function["returns"] + function["locals"]:
            self.slots[item["name"]] = (len(self.slots), item["type"])
        for name, kind in function["temp_types"].items():
            self.slots[name] = (len(self.slots), kind)

    def local(self, name, *, store=False):
        slot, kind = self.slots[name]
        opcode = 0x19 if kind == "int[]" else 0x15  # aload / iload
        if store:
            opcode += 0x21  # astore / istore
        if slot < 256:
            self.emit(opcode, bytes([slot]))
        else:
            self.emit(0xc4, bytes([opcode]) + u2(slot))  # wide

    def push(self, value):
        value = int(value)
        if -1 <= value <= 5:
            self.emit(0x03 + value)
        elif -128 <= value <= 127:
            self.emit(0x10, bytes([value & 255]))
        else:
            self.emit(0x13, self.module.integer(value))  # ldc_w

    def load(self, operand):
        if "const" in operand:
            self.push(operand["const"])
        else:
            self.local(operand["ref"])

    def invoke(self, opcode, owner, name, signature):
        self.emit(opcode, self.module.method_ref(owner, name, signature))

    def call(self, ins):
        for arg in ins["args"]:
            self.load(arg)
        self.max_stack = max(self.max_stack, len(ins["args"]))
        name = ins["function"]
        if name == "length":
            self.invoke(0xb6, ARRAY, "length", "()I")
        else:
            self.invoke(0xb8, self.module.name, name, self.signatures[name])
        if len(ins["dests"]) == 1:
            self.local(ins["dests"][0], store=True)
            return

        # Keep the one returned tuple on the stack until every element is read.
        objects = result_descriptor(ins["types"]) == OBJECTS
        for index, (dest, kind) in enumerate(zip(ins["dests"], ins["types"])):
            self.emit(0x59)  # dup
            self.push(index)
            self.emit(0x32 if objects else 0x2e)  # aaload / iaload
            if objects:
                self.emit(0xc0, self.module.clazz(ARRAY if kind == "int[]" else INTEGER))
                if kind == "int":
                    self.invoke(0xb6, INTEGER, "intValue", "()I")
            self.local(dest, store=True)
        self.emit(0x57)  # pop

    def check(self, ins):
        self.load(ins["arg"])
        message = f"{ins['op']} failed at {ins['line']}:{ins['column']}"
        error = "java/lang/AssertionError"
        self.emit(0x9a, u2(14))  # ifne skips the 11-byte throw sequence
        self.emit(0xbb, self.module.clazz(error))
        self.emit(0x59)
        self.emit(0x13, self.module.string(message))
        self.invoke(0xb7, error, "<init>", "(Ljava/lang/Object;)V")
        self.emit(0xbf)

    def instruction(self, ins):
        op = ins["op"]
        if op == "call":
            self.call(ins)
            return
        if op in ("assert", "assume"):
            self.check(ins)
            return
        if op == "const":
            self.push(ins["value"])
        elif op == "copy":
            self.load(ins["src"])
        elif op == "unary":
            self.load(ins["arg"])
            if ins["operator"] == "-":
                self.emit(0x74)  # ineg
            else:
                self.push(1)
                self.emit(0x82)  # ixor
        elif op == "binary":
            self.load(ins["left"])
            self.load(ins["right"])
            operator = ins["operator"]
            if operator in ARITHMETIC:
                self.emit(ARITHMETIC[operator])
            else:
                self.emit(COMPARE[operator], u2(7))
                self.push(0)
                self.emit(0xa7, u2(4))  # goto past iconst_1
                self.push(1)
        elif op in ("array_get", "array_set"):
            self.load(ins["array"])
            self.load(ins["index"])
            if op == "array_get":
                self.invoke(0xb6, ARRAY, "get", "(I)I")
            else:
                self.load(ins["value"])
                self.invoke(0xb6, ARRAY, "with", "(II)" + ARRAY_DESC)
        else:
            raise ValueError(f"{ins['line']}:{ins['column']} unsupported instruction {op}")
        self.local(ins["dest"], store=True)

    def return_values(self, values):
        kinds = [item["type"] for item in self.function["returns"]]
        if len(values) == 1:
            self.load(values[0])
            self.emit(0xac if kinds[0] == "int" else 0xb0)
            return

        objects = result_descriptor(kinds) == OBJECTS
        self.push(len(values))
        if objects:
            self.emit(0xbd, self.module.clazz("java/lang/Object"))
        else:
            self.emit(0xbc, b"\x0a")  # newarray int
        for index, (value, kind) in enumerate(zip(values, kinds)):
            self.emit(0x59)
            self.push(index)
            self.load(value)
            if objects and kind == "int":
                self.invoke(0xb8, INTEGER, "valueOf", "(I)Ljava/lang/Integer;")
            self.emit(0x53 if objects else 0x4f)  # aastore / iastore
        self.emit(0xb0)

    def compile(self):
        fn = self.function
        # Undefined reads in Funny still require verifier-compatible local types.
        for item in fn["returns"] + fn["locals"]:
            self.emit(0x01 if item["type"] == "int[]" else 0x03)
            self.local(item["name"], store=True)
        for block in fn["blocks"]:
            self.code.mark(block["label"])
            for ins in block["instructions"]:
                self.instruction(ins)
            term = block["terminator"]
            if term["op"] == "branch":
                self.load(term["cond"])
                self.emit(0x99, u2(8))  # ifeq skips the first goto_w
                self.code.jump(term["true"])
                self.code.jump(term["false"])
            elif term["op"] == "jump":
                self.code.jump(term["target"])
            else:
                self.return_values(term["values"])
        name = fn["name"]
        self.module.add_method(name, self.signatures[name], self.code.finish(),
                               self.max_stack, len(self.slots))


def emit_class(program, name):
    module = ClassFile(name)
    signatures = {item["name"]: descriptor(item["after"]) for item in program["functions"]}
    for item in program["functions"]:
        Method(module, signatures, item["after"]).compile()
    return module.serialize()

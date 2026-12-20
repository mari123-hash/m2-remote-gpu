"""Hand-assembled SPIR-V for the Phase 3 demo shaders.

The Windows client has no glslang, so the demo ships real SPIR-V
bytes assembled here (deterministic, stdlib only). This is the same
pair the Mac-side GLSL fallback compiles:

  vertex:   layout(set=0,binding=0) uniform MVP { mat4 mvp; }
            in vec2 pos (loc 0), in vec2 uv (loc 1), out vec2 v_uv
            gl_Position = mvp * vec4(pos.x, -pos.y, 0, 1)
            (protocol NDC is y-up, Vulkan clip y is down; same
            convention as the fixed triangle shader)
  fragment: layout(set=0,binding=1) uniform sampler2D tex;
            in vec2 v_uv, out vec4 color = texture(tex, v_uv)

SPIR-V 1.0, Logical addressing, GLSL450 memory model. Word layout
follows the SPIR-V spec; ids are allocated sequentially below.
The first M2 run failed at vkCreateGraphicsPipelines (VkResult=-3).
Corrected matrix multiply and sampling opcodes, specified the MVP
matrix layout and moved Position into gl_PerVertex. These changes
remain UNVERIFIED on hardware pending a MoltenVK rerun.
"""
from __future__ import annotations

import struct

# Opcodes (SPIR-V spec, core instruction set)
OP = {
    "Source": 3, "Name": 5, "MemberName": 6, "MemoryModel": 14, "EntryPoint": 15,
    "ExecutionMode": 16, "Capability": 17, "TypeVoid": 19,
    "TypeInt": 21, "TypeFloat": 22, "TypeVector": 23, "TypeMatrix": 24,
    "TypeImage": 25, "TypeSampledImage": 27,
    "TypeStruct": 30, "TypePointer": 32, "TypeFunction": 33,
    "Constant": 43, "Function": 54, "FunctionEnd": 56,
    "Variable": 59, "Load": 61, "Store": 62, "AccessChain": 65,
    "Decorate": 71, "MemberDecorate": 72, "CompositeConstruct": 80,
    "CompositeExtract": 81, "ImageSampleImplicitLod": 87,
    "MatrixTimesVector": 145, "FNegate": 127, "Label": 248, "Return": 253,
}
CAP_SHADER = 1
ADDR_LOGICAL, MEM_GLSL450 = 0, 1
EXEC_VERTEX, EXEC_FRAGMENT = 0, 4
MODE_ORIGIN_UPPER_LEFT = 7
SC_UNIFORM_CONSTANT, SC_INPUT, SC_UNIFORM, SC_OUTPUT = 0, 1, 2, 3
DEC_COL_MAJOR, DEC_MATRIX_STRIDE = 5, 7
DEC_BLOCK, DEC_BUILTIN, DEC_LOCATION = 2, 11, 30
DEC_BINDING, DEC_DESCRIPTOR_SET, DEC_OFFSET = 33, 34, 35
BUILTIN_POSITION = 0
DIM_2D, IMG_FORMAT_UNKNOWN = 1, 0
FUNC_NONE = 0


class _Asm:
    def __init__(self):
        self.words = []
        self.next_id = 1

    def id(self):
        value = self.next_id
        self.next_id += 1
        return value

    def emit(self, opcode, *operands):
        self.words.append(((1 + len(operands)) << 16) | opcode)
        self.words.extend(operands)

    def string_words(self, text):
        data = text.encode() + b"\0"
        data += b"\0" * (-len(data) % 4)
        return list(struct.unpack("<%dI" % (len(data) // 4), data))

    def build(self):
        header = [0x07230203, 0x00010000, 0, self.next_id, 0]
        return struct.pack("<%dI" % (len(header) + len(self.words)),
                           *(header + self.words))


def _float_bits(value):
    return struct.unpack("<I", struct.pack("<f", value))[0]


def vertex_spirv(depth=False):
    """With depth, location 0 is vec3 and its z replaces the constant zero."""
    a = _Asm()
    void, flt = a.id(), a.id()
    vec2, vec4, mat4 = a.id(), a.id(), a.id()
    per_vertex, ptr_per_vertex, per_vertex_out = a.id(), a.id(), a.id()
    mvp_struct = a.id()
    ptr_uniform_struct, ptr_uniform_mat4 = a.id(), a.id()
    ptr_in_vec2, ptr_out_vec2, ptr_out_vec4 = a.id(), a.id(), a.id()
    fn_type = a.id()
    zero, one = a.id(), a.id()
    int_type, zero_i = a.id(), a.id()
    pos, uv_in, uv_out, gl_pos, mvp = (a.id() for _ in range(5))
    main, label = a.id(), a.id()
    loaded_pos, loaded_uv = a.id(), a.id()
    pos_x, pos_y, neg_y = a.id(), a.id(), a.id()
    mvp_ptr, loaded_mvp = a.id(), a.id()
    vec4_value, clip = a.id(), a.id()
    pos_type, pos_ptr, pos_z = vec2, ptr_in_vec2, zero
    if depth:
        pos_type, pos_ptr, pos_z = a.id(), a.id(), a.id()

    a.emit(OP["Capability"], CAP_SHADER)
    a.emit(OP["MemoryModel"], ADDR_LOGICAL, MEM_GLSL450)
    a.emit(OP["EntryPoint"], EXEC_VERTEX, main,
           *a.string_words("main"), pos, uv_in, uv_out, per_vertex_out)
    a.emit(OP["Source"], 2, 450)
    for target, name in ((main, "main"), (per_vertex, "gl_PerVertex"),
                         (per_vertex_out, ""), (mvp_struct, "MVP"), (mvp, "mvp"),
                         (pos, "pos"), (uv_in, "uv"), (uv_out, "v_uv")):
        a.emit(OP["Name"], target, *a.string_words(name))
    a.emit(OP["MemberName"], per_vertex, 0, *a.string_words("gl_Position"))
    a.emit(OP["MemberName"], mvp_struct, 0, *a.string_words("mvp"))
    a.emit(OP["Decorate"], per_vertex, DEC_BLOCK)
    a.emit(OP["MemberDecorate"], per_vertex, 0, DEC_BUILTIN, BUILTIN_POSITION)
    a.emit(OP["Decorate"], mvp_struct, DEC_BLOCK)
    a.emit(OP["MemberDecorate"], mvp_struct, 0, DEC_COL_MAJOR)
    a.emit(OP["MemberDecorate"], mvp_struct, 0, DEC_MATRIX_STRIDE, 16)
    a.emit(OP["MemberDecorate"], mvp_struct, 0, DEC_OFFSET, 0)
    a.emit(OP["Decorate"], pos, DEC_LOCATION, 0)
    a.emit(OP["Decorate"], uv_in, DEC_LOCATION, 1)
    a.emit(OP["Decorate"], uv_out, DEC_LOCATION, 0)
    a.emit(OP["Decorate"], mvp, DEC_DESCRIPTOR_SET, 0)
    a.emit(OP["Decorate"], mvp, DEC_BINDING, 0)
    a.emit(OP["TypeVoid"], void)
    a.emit(OP["TypeFloat"], flt, 32)
    a.emit(OP["TypeVector"], vec2, flt, 2)
    if depth:
        a.emit(OP["TypeVector"], pos_type, flt, 3)
        a.emit(OP["TypePointer"], pos_ptr, SC_INPUT, pos_type)
    a.emit(OP["TypeVector"], vec4, flt, 4)
    a.emit(OP["TypeMatrix"], mat4, vec4, 4)
    a.emit(OP["TypeStruct"], per_vertex, vec4)
    a.emit(OP["TypePointer"], ptr_per_vertex, SC_OUTPUT, per_vertex)
    a.emit(OP["TypeStruct"], mvp_struct, mat4)
    a.emit(OP["TypePointer"], ptr_uniform_struct, SC_UNIFORM, mvp_struct)
    a.emit(OP["TypePointer"], ptr_uniform_mat4, SC_UNIFORM, mat4)
    a.emit(OP["TypePointer"], ptr_in_vec2, SC_INPUT, vec2)
    a.emit(OP["TypePointer"], ptr_out_vec2, SC_OUTPUT, vec2)
    a.emit(OP["TypePointer"], ptr_out_vec4, SC_OUTPUT, vec4)
    a.emit(OP["TypeFunction"], fn_type, void)
    a.emit(OP["TypeInt"], int_type, 32, 1)
    a.emit(OP["Constant"], flt, zero, _float_bits(0.0))
    a.emit(OP["Constant"], flt, one, _float_bits(1.0))
    a.emit(OP["Constant"], int_type, zero_i, 0)
    a.emit(OP["Variable"], pos_ptr, pos, SC_INPUT)
    a.emit(OP["Variable"], ptr_in_vec2, uv_in, SC_INPUT)
    a.emit(OP["Variable"], ptr_out_vec2, uv_out, SC_OUTPUT)
    a.emit(OP["Variable"], ptr_per_vertex, per_vertex_out, SC_OUTPUT)
    a.emit(OP["Variable"], ptr_uniform_struct, mvp, SC_UNIFORM)
    a.emit(OP["Function"], void, main, FUNC_NONE, fn_type)
    a.emit(OP["Label"], label)
    a.emit(OP["Load"], pos_type, loaded_pos, pos)
    a.emit(OP["Load"], vec2, loaded_uv, uv_in)
    a.emit(OP["Store"], uv_out, loaded_uv)
    a.emit(OP["CompositeExtract"], flt, pos_x, loaded_pos, 0)
    a.emit(OP["CompositeExtract"], flt, pos_y, loaded_pos, 1)
    a.emit(OP["AccessChain"], ptr_uniform_mat4, mvp_ptr, mvp, zero_i)
    a.emit(OP["Load"], mat4, loaded_mvp, mvp_ptr)
    if depth:
        a.emit(OP["CompositeExtract"], flt, pos_z, loaded_pos, 2)
    a.emit(OP["FNegate"], flt, neg_y, pos_y)
    a.emit(OP["CompositeConstruct"], vec4, vec4_value,
           pos_x, neg_y, pos_z, one)
    a.emit(OP["MatrixTimesVector"], vec4, clip, loaded_mvp, vec4_value)
    a.emit(OP["AccessChain"], ptr_out_vec4, gl_pos, per_vertex_out, zero_i)
    a.emit(OP["Store"], gl_pos, clip)
    a.emit(OP["Return"])
    a.emit(OP["FunctionEnd"])
    return a.build()


def fragment_spirv():
    a = _Asm()
    void, flt = a.id(), a.id()
    vec2, vec4 = a.id(), a.id()
    image, sampled = a.id(), a.id()
    ptr_in_vec2, ptr_out_vec4, ptr_tex = a.id(), a.id(), a.id()
    fn_type = a.id()
    uv, color, tex = a.id(), a.id(), a.id()
    main, label = a.id(), a.id()
    loaded_uv, loaded_tex, sampled_color = a.id(), a.id(), a.id()

    a.emit(OP["Capability"], CAP_SHADER)
    a.emit(OP["MemoryModel"], ADDR_LOGICAL, MEM_GLSL450)
    a.emit(OP["EntryPoint"], EXEC_FRAGMENT, main,
           *a.string_words("main"), uv, color)
    a.emit(OP["ExecutionMode"], main, MODE_ORIGIN_UPPER_LEFT)
    a.emit(OP["Source"], 2, 450)
    for target, name in ((main, "main"), (uv, "v_uv"), (color, "color"),
                         (tex, "tex")):
        a.emit(OP["Name"], target, *a.string_words(name))
    a.emit(OP["Decorate"], uv, DEC_LOCATION, 0)
    a.emit(OP["Decorate"], color, DEC_LOCATION, 0)
    a.emit(OP["Decorate"], tex, DEC_DESCRIPTOR_SET, 0)
    a.emit(OP["Decorate"], tex, DEC_BINDING, 1)
    a.emit(OP["TypeVoid"], void)
    a.emit(OP["TypeFloat"], flt, 32)
    a.emit(OP["TypeVector"], vec2, flt, 2)
    a.emit(OP["TypeVector"], vec4, flt, 4)
    # OpTypeImage: sampled type, Dim, Depth, Arrayed, MS, Sampled, Format
    a.emit(OP["TypeImage"], image, flt, DIM_2D, 0, 0, 0, 1,
           IMG_FORMAT_UNKNOWN)
    a.emit(OP["TypeSampledImage"], sampled, image)
    a.emit(OP["TypePointer"], ptr_in_vec2, SC_INPUT, vec2)
    a.emit(OP["TypePointer"], ptr_out_vec4, SC_OUTPUT, vec4)
    a.emit(OP["TypePointer"], ptr_tex, SC_UNIFORM_CONSTANT, sampled)
    a.emit(OP["TypeFunction"], fn_type, void)
    a.emit(OP["Variable"], ptr_in_vec2, uv, SC_INPUT)
    a.emit(OP["Variable"], ptr_out_vec4, color, SC_OUTPUT)
    a.emit(OP["Variable"], ptr_tex, tex, SC_UNIFORM_CONSTANT)
    a.emit(OP["Function"], void, main, FUNC_NONE, fn_type)
    a.emit(OP["Label"], label)
    a.emit(OP["Load"], vec2, loaded_uv, uv)
    a.emit(OP["Load"], sampled, loaded_tex, tex)
    a.emit(OP["ImageSampleImplicitLod"], vec4, sampled_color,
           loaded_tex, loaded_uv)
    a.emit(OP["Store"], color, sampled_color)
    a.emit(OP["Return"])
    a.emit(OP["FunctionEnd"])
    return a.build()


def triangle_spirv():
    """Descriptor-free XY vertex shader and solid orange fragment shader."""
    return _triangle_stage(True), _triangle_stage(False)


def _triangle_stage(vertex):
    a = _Asm()

    def emit(name, *args):
        a.emit(OP[name], *args)

    void, function, scalar, vec4, output_ptr, output, main = [a.id() for _ in range(7)]
    interface = [output]
    if vertex:
        vec2, input_ptr, position = a.id(), a.id(), a.id()
        interface.append(position)
    emit("Capability", CAP_SHADER)
    emit("MemoryModel", ADDR_LOGICAL, MEM_GLSL450)
    emit("EntryPoint", EXEC_VERTEX if vertex else EXEC_FRAGMENT,
         main, *a.string_words("main"), *interface)
    if vertex:
        emit("Decorate", position, DEC_LOCATION, 0)
        emit("Decorate", output, DEC_BUILTIN, BUILTIN_POSITION)
    else:
        emit("ExecutionMode", main, MODE_ORIGIN_UPPER_LEFT)
        emit("Decorate", output, DEC_LOCATION, 0)
    emit("TypeVoid", void)
    emit("TypeFunction", function, void)
    emit("TypeFloat", scalar, 32)
    emit("TypeVector", vec4, scalar, 4)
    emit("TypePointer", output_ptr, SC_OUTPUT, vec4)
    emit("Variable", output_ptr, output, SC_OUTPUT)
    if vertex:
        emit("TypeVector", vec2, scalar, 2)
        emit("TypePointer", input_ptr, SC_INPUT, vec2)
        emit("Variable", input_ptr, position, SC_INPUT)
    zero, half, one = a.id(), a.id(), a.id()
    for key, value in ((zero, 0.), (half, .5), (one, 1.)):
        emit("Constant", scalar, key, _float_bits(value))
    emit("Function", void, main, FUNC_NONE, function)
    emit("Label", a.id())
    result = a.id()
    if vertex:
        pos, x, y, neg_y = a.id(), a.id(), a.id(), a.id()
        emit("Load", vec2, pos, position)
        emit("CompositeExtract", scalar, x, pos, 0)
        emit("CompositeExtract", scalar, y, pos, 1)
        emit("FNegate", scalar, neg_y, y)
        emit("CompositeConstruct", vec4, result, x, neg_y, zero, one)
    else:
        emit("CompositeConstruct", vec4, result, one, half, zero, one)
    emit("Store", output, result)
    emit("Return")
    emit("FunctionEnd")
    return a.build()

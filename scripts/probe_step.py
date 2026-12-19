# -*- coding: utf-8 -*-
"""Probe STEP structure with OCP XDE reader."""
import sys, time
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
from OCP.TDataStd import TDataStd_Name
from OCP.TopLoc import TopLoc_Location


def label_name(label):
    try:
        attr = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
            return attr.Get().ToExtString()
    except Exception as e:
        try:
            a = TDataStd_Name.Get_s(label)
            return a.Get().ToExtString()
        except Exception:
            pass
    return ""


def dump_label(shape_tool, label, depth=0, maxdepth=6):
    name = label_name(label)
    try:
        is_asm = shape_tool.IsAssembly_s(label)
        is_ref = shape_tool.IsReference_s(label)
        is_simple = shape_tool.IsSimpleShape_s(label)
    except Exception as e:
        is_asm = is_ref = is_simple = False
    print("  " * depth + f"- [{label.Tag()}] name={name!r} asm={is_asm} ref={is_ref} simple={is_simple}")
    if depth >= maxdepth:
        return
    comps = TDF_LabelSequence()
    try:
        shape_tool.GetComponents_s(label, comps, False)
    except Exception:
        return
    print("  " * depth + f"  components: {comps.Length()}")
    for i in range(1, comps.Length() + 1):
        comp = comps.Value(i)
        dump_label(shape_tool, comp, depth + 1, maxdepth)


def main(path):
    t0 = time.time()
    doc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True)
    reader.SetColorMode(True)
    reader.SetLayerMode(True)
    reader.SetPropsMode(True)
    status = reader.ReadFile(path)
    print("ReadFile:", status, "elapsed", time.time() - t0)
    reader.Transfer(doc)
    print("Transfer elapsed", time.time() - t0)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots = TDF_LabelSequence()
    st.GetFreeShapes(roots)
    print("free shapes:", roots.Length())
    for i in range(1, roots.Length() + 1):
        dump_label(st, roots.Value(i))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else r"D:\models\NECK_stp.stp")
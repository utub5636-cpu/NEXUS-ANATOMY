import json, struct, pathlib, sys
root=pathlib.Path(sys.argv[1])
for name in ['vendor/three/build/three.module.js','vendor/three/examples/jsm/loaders/GLTFLoader.js','vendor/three/examples/jsm/controls/OrbitControls.js','vendor/three/examples/jsm/libs/meshopt_decoder.module.js','models/anatomy-male.glb','models/anatomy-female.glb','models/LICENSE.txt']:
    p=root/name
    assert p.is_file() and p.stat().st_size, name
    if p.suffix=='.glb':
        data=p.read_bytes()
        assert struct.unpack_from('<4sII',data)==(b'glTF',2,len(data)), name
        n,kind=struct.unpack_from('<I4s',data,12)
        assert kind==b'JSON' and n%4==0 and 20+n<=len(data)
        doc=json.loads(data[20:20+n])
        assert doc.get('meshes')
        assert not any('uri' in x and not x['uri'].startswith('data:') for k in ('buffers','images') for x in doc.get(k,[]))
    print(name, 'OK')

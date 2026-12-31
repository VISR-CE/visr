#!/usr/bin/env python3
"""Test native XISO import with synthetic, non-proprietary disc images."""
from pathlib import Path
import hashlib
import os
import random
import struct
import subprocess
import tempfile
import unittest

from probe_timeouts import PROBE_RUN_SECONDS

ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/'build/ios/xiso-tests'
BUILD.mkdir(parents=True,exist_ok=True)
PROBE=BUILD/'probe'
subprocess.run(['xcrun','clang','-std=c11','-Wall','-Wextra','-Werror','-g',
    '-fsanitize=address,undefined','-Iport/runtime','-framework','CoreFoundation','port/runtime/xiso.c','port/linux/src/player_text.c',
    'port/ios/tests/xiso_probe.c','-o',str(PROBE)],cwd=ROOT,check=True)
# the same importer as the builds that play the game's movies compile it
MOVIE_PROBE=BUILD/'probe-movies'
subprocess.run(['xcrun','clang','-std=c11','-Wall','-Wextra','-Werror','-g','-DHALO_BINK=1',
    '-fsanitize=address,undefined','-Iport/runtime','-framework','CoreFoundation','port/runtime/xiso.c','port/linux/src/player_text.c',
    'port/ios/tests/xiso_probe.c','-o',str(MOVIE_PROBE)],cwd=ROOT,check=True)
# the reader of the desktop builds, over the C library in place of SDL
LINUX_PROBE=BUILD/'probe-linux'
subprocess.run(['xcrun','clang','-std=gnu11','-Wall','-Wextra','-Werror','-g','-fsanitize=address,undefined',
    '-Dst_atim=st_atimespec','-Dst_mtim=st_mtimespec','-Dst_ctim=st_ctimespec','-Iport/ios/tests/sdl_files','port/linux/src/xiso.c','port/linux/src/player_text.c','port/linux/src/posix_files.c','port/ios/tests/linux_xiso_probe.c',
    '-o',str(LINUX_PROBE)],cwd=ROOT,check=True)
NAMES=['ui.map','a10.map','a30.map','a50.map','b30.map','b40.map','c10.map','c20.map','c40.map','d20.map','d40.map']
MAGIC=b'MICROSOFT*XBOX*MEDIA'


def fixture(path, build='01.10.12.2276', names=None, partition=0, movies=None):
    names=NAMES if names is None else names
    entries=bytearray(2048);payloads={}
    with path.open('wb') as image:
        header=bytearray(2048);header[:20]=header[0x7ec:]=MAGIC
        struct.pack_into('<II',header,20,40,2048)
        image.seek(partition+0x10000);image.write(header)
        root=bytearray(2048);struct.pack_into('<HHIIBB',root,0,0,0,41,2048,16,4);root[14:18]=b'maps'
        if movies is not None:
            # a second root entry, the bink folder, to the right of maps; its files from sector 200
            struct.pack_into('<H',root,2,5)
            struct.pack_into('<HHIIBB',root,20,0,0,42,2048,16,4);root[34:38]=b'bink'
            table=bytearray(2048)
            for i,name in enumerate(movies):
                data=bytes([0x40+i])*(3000+i)
                payloads['bink/'+name.lower()]=data
                image.seek(partition+(200+i*2)*2048);image.write(data)
                struct.pack_into('<HHIIBB',table,i*64,0,(i+1)*16 if i+1<len(movies) else 0,200+i*2,len(data),0,len(name))
                table[i*64+14:i*64+14+len(name)]=name.encode()
            image.seek(partition+42*2048);image.write(table)
        image.seek(partition+40*2048);image.write(root)
        for i,name in enumerate(names):
            sector=64+i*2
            data=bytearray(3072);data[:4]=b'daeh';data[2044:2048]=b'toof'
            struct.pack_into('<I',data,4,5);data[64:64+len(build)]=build.encode()
            data[2048:]=bytes([i+1])*1024;payloads[name.lower()]=bytes(data)
            image.seek(partition+sector*2048);image.write(data)
            struct.pack_into('<HHIIBB',entries,i*64,0,(i+1)*16 if i+1<len(names) else 0,sector,len(data),0,len(name))
            entries[i*64+14:i*64+14+len(name)]=name.encode()
        image.seek(partition+41*2048);image.write(entries)
    return payloads


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.image=self.root/'halo.xiso';self.dest=self.root/'out';self.dest.mkdir()
    def tearDown(self):self.temp.cleanup()
    probe=PROBE
    def invoke(self, *args):
        result=subprocess.run([str(self.probe),*map(str,args)],text=True,capture_output=True,
                              env={**os.environ,'ASAN_OPTIONS':'detect_leaks=0'},timeout=PROBE_RUN_SECONDS)
        self.assertNotIn('Sanitizer',result.stderr,result.stderr)
        self.assertNotIn('runtime error:',result.stderr,result.stderr)
        self.assertIn(result.returncode,(0,1),result.stderr)
        return result
    def extract(self, expect=None, cancel=None):
        before=hashlib.sha256(self.image.read_bytes()).digest()
        args=['extract',self.image,self.dest]
        if cancel:args.append(cancel)
        result=self.invoke(*args)
        self.assertEqual(before,hashlib.sha256(self.image.read_bytes()).digest(),'source was changed')
        if expect:
            self.assertEqual(result.returncode,1,result.stdout)
            self.assertIn(expect,result.stdout)
            self.assertFalse((self.dest/'maps').exists())
        else:self.assertEqual(result.returncode,0,result.stdout)
        return result
    def patch(self,offset,data):
        with self.image.open('r+b') as f:f.seek(offset);f.write(data)
    def test_supported_releases_and_exact_bytes(self):
        for build in ('01.10.12.2276','01.01.14.2342'):
            with self.subTest(build=build):
                self.dest=self.root/build;self.dest.mkdir()
                payloads=fixture(self.image,build)
                self.extract()
                for name,data in payloads.items():self.assertEqual(data,(self.dest/'maps'/name).read_bytes())
                self.assertEqual(self.invoke('ready',self.dest/'maps').returncode,0)
    def plan(self, received, total=None):
        result=self.invoke('plan',self.image,received,self.image.stat().st_size if total is None else total)
        return [tuple(map(int,line.split())) for line in result.stdout.splitlines()]
    def test_plan_keeps_only_what_an_import_reads(self):
        """the Apple TV's upload: no plan until the directories have arrived; then the ranges an import reads, and
        an image holding only those (holes elsewhere) imports whole, the image used up as it goes"""
        for partition in (0,0x02080000):
            with self.subTest(partition=partition):
                self.dest=self.root/f'out-{partition}';self.dest.mkdir()
                payloads=fixture(self.image,partition=partition)
                whole=self.image.read_bytes()
                # (the volume descriptor is at sector 32, the root directory at 40, the maps' at 41)
                self.assertEqual(self.plan(partition+0x10000+1024),[])
                self.assertEqual(self.plan(partition+41*2048),[])
                ranges=self.plan(partition+42*2048)
                self.assertTrue(ranges)
                self.assertEqual(ranges,sorted(ranges))
                self.assertTrue(all(a<b and b<=len(whole) for a,b in ranges))
                self.assertTrue(all(ranges[i][1]<ranges[i+1][0] for i in range(len(ranges)-1)),'ranges overlap or touch')
                kept=sum(b-a for a,b in ranges)
                self.assertEqual(kept,2048*3+sum(len(data) for data in payloads.values()))
                # what a receiver that follows the plan has on disk
                sparse=bytearray(len(whole))
                for a,b in ranges:sparse[a:b]=whole[a:b]
                self.image.write_bytes(sparse)
                result=self.invoke('consume',self.image,self.dest)
                self.assertEqual(result.returncode,0,result.stdout)
                for name,data in payloads.items():self.assertEqual(data,(self.dest/'maps'/name).read_bytes())
                self.assertEqual(self.image.stat().st_size,len(whole))
    def share(self, names, size, sector=300, build=b'01.10.12.2276'):
        """points every named map at one valid map of `size` bytes, as an image rebuilt to store identical files once
        does; returns that map"""
        data=bytearray(size);data[:4]=b'daeh';data[2044:2048]=b'toof'
        struct.pack_into('<I',data,4,5);data[64:64+len(build)]=build
        data[2048:]=(bytes(range(1,252))*(size//251+1))[:size-2048]
        self.patch(sector*2048,data)
        for index,name in enumerate(NAMES):
            if name in names:self.patch(41*2048+index*64+4,struct.pack('<II',sector,size))
        return bytes(data)
    def test_shared_bytes_import_whole(self):
        """two names on the same bytes both get them, also when the import uses the image up as it goes"""
        for command in ('extract','consume'):
            with self.subTest(command=command):
                self.dest=self.root/command;self.dest.mkdir()
                payloads=fixture(self.image)
                same=self.share(['ui.map','c10.map','d40.map'],256<<10)
                payloads.update({'ui.map':same,'c10.map':same,'d40.map':same})
                result=self.invoke(command,self.image,self.dest)
                self.assertEqual(result.returncode,0,result.stdout)
                for name,data in payloads.items():self.assertEqual(data,(self.dest/'maps'/name).read_bytes(),name)
        self.assertLessEqual(self.image.stat().st_blocks*512,self.image.stat().st_size-(256<<10),'the shared bytes were not given back')
    def test_plan_refuses_what_is_no_disc_image(self):
        self.image.write_bytes(os.urandom(1<<20))
        self.assertEqual(self.plan(1<<20),[])
        fixture(self.image)
        self.patch(41*2048+4,struct.pack('<I',0x7fffffff))    # a map past the end of the image
        self.assertEqual(self.plan(self.image.stat().st_size),[])
    def add_executable(self, data, partition=0):
        """adds default.xbe to the fixture's root directory, after maps"""
        entry=bytearray(28);struct.pack_into('<HHIIBB',entry,0,0,0,200,len(data),0,11);entry[14:25]=b'default.xbe'
        self.patch(partition+40*2048+2,struct.pack('<H',5));self.patch(partition+40*2048+20,bytes(entry))
        self.patch(partition+200*2048,data)
    def test_loading_picture_from_executable(self):
        import sys;sys.path.insert(0,str(ROOT/'tools'));import loading_picture
        # a made-up picture in the executable's form: 320, 240, then runs (count in the high four bits, gray in the low)
        runs=bytes(0xf0|(n*7)%16 for n in range(320*240//15))
        executable=os.urandom(3000)+struct.pack('<II',320,240)+runs+os.urandom(500)
        fixture(self.image);self.add_executable(executable);self.extract()
        pixels=b''.join(bytes([(run&15)<<4])*(run>>4) for run in runs)
        self.assertEqual(loading_picture.find_picture(executable),pixels)
        self.assertEqual((self.dest/'maps'/'loading.tga').read_bytes(),loading_picture.tga(pixels))
        self.assertEqual(self.invoke('ready',self.dest/'maps').returncode,0)
    def test_no_loading_picture(self):
        # an executable without one, and a disc without an executable: the import succeeds, with no picture
        fixture(self.image);self.add_executable(struct.pack('<II',320,240)+bytes(8000));self.extract()
        self.assertFalse((self.dest/'maps'/'loading.tga').exists())
        self.dest=self.root/'bare';self.dest.mkdir();fixture(self.image);self.extract()
        self.assertFalse((self.dest/'maps'/'loading.tga').exists())
    def test_loading_picture_file_not_a_picture(self):
        # maps/loading.tga that is not the 320 by 240 picture is left on the disc, and is no map
        fixture(self.image,names=[*NAMES,'loading.tga']);self.extract()
        self.assertFalse((self.dest/'maps'/'loading.tga').exists())
    def test_whole_disc_partition(self):
        fixture(self.image,partition=0x02080000);self.extract()
    def test_bad_magic(self):
        fixture(self.image);self.patch(0x10000,b'NOPE');self.extract('not an Xbox XISO')
    def test_truncated_extent(self):
        fixture(self.image);self.patch(41*2048+8,struct.pack('<I',0xffffffff));self.extract('truncated')
    def test_missing_campaign(self):
        fixture(self.image,names=NAMES[:-1]);self.extract('d40.map is missing')
    def test_wrong_game_cache(self):
        fixture(self.image);self.patch(64*2048+4,struct.pack('<I',7));self.extract('not an original Xbox Halo map')
    def test_unsupported_build(self):
        fixture(self.image,build='99.99.99.9999');self.extract('Unsupported Xbox map build')
    def test_mixed_releases(self):
        fixture(self.image);self.patch(66*2048+64,b'01.01.14.2342');self.extract('mixed map releases')
    def test_traversal(self):
        fixture(self.image,names=['../ui.map',*NAMES[1:]]);self.extract('unsafe filename')
    def test_duplicate_case(self):
        fixture(self.image,names=['UI.MAP',*NAMES]);self.extract('duplicate filenames')
    def test_cycle(self):
        fixture(self.image);self.patch(41*2048+64+2,struct.pack('<H',16));self.extract('damaged directory tree')
    def test_empty_directory(self):
        fixture(self.image);self.patch(41*2048,struct.pack('<H',0xffff));self.extract('ui.map is missing')
    def test_cancel_and_retry(self):
        fixture(self.image);self.extract('canceled',cancel=1)
        self.assertEqual(self.invoke('ready',self.dest/'maps.partial').returncode,1)
        self.dest=self.root/'retry';self.dest.mkdir();self.extract()
    def test_existing_files_preserved(self):
        fixture(self.image);maps=self.dest/'maps';maps.mkdir();(maps/'keep').write_text('keep')
        result=self.invoke('extract',self.image,self.dest)
        self.assertEqual(result.returncode,1);self.assertIn('already contains maps',result.stdout)
        self.assertEqual((maps/'keep').read_text(),'keep')
    def test_malformed_directory_mutations(self):
        fixture(self.image);original=self.image.read_bytes();rng=random.Random(27)
        for n in range(60):
            data=bytearray(original)
            offset=41*2048+rng.randrange(len(NAMES))*64+rng.randrange(14)
            data[offset]=rng.randrange(256);self.image.write_bytes(data)
            dest=self.root/f'fuzz-{n}';dest.mkdir();self.invoke('extract',self.image,dest)



class MovieImportTests(ImportTests):
    """every import test again as a build with movies runs it, and the movies themselves"""
    probe=MOVIE_PROBE
    MOVIES=['intro.bik','credits.bik','attract1.bik','attract2.bik','Intro_DE.bik','credits.txt','other.bik']
    def test_intro_and_credits_only(self):
        payloads=fixture(self.image,movies=self.MOVIES);self.extract()
        self.assertEqual(sorted(path.name for path in (self.dest/'bink').iterdir()),['credits.bik','intro.bik','intro_de.bik'])
        for name in ('intro.bik','credits.bik','intro_de.bik'):
            self.assertEqual(payloads['bink/'+name],(self.dest/'bink'/name).read_bytes())
        self.assertFalse((self.dest/'bink.partial').exists())
        self.assertEqual(self.invoke('ready',self.dest/'maps').returncode,0)
    def test_no_movies_without_the_decoder(self):
        fixture(self.image,movies=self.MOVIES);self.probe=PROBE;self.extract()
        self.assertFalse((self.dest/'bink').exists())
    def test_disc_without_movies(self):
        fixture(self.image,movies=[]);self.extract()
        self.assertFalse((self.dest/'bink').exists())
        fixture(self.image,movies=['attract1.bik']);self.dest=self.root/'attract';self.dest.mkdir();self.extract()
        self.assertFalse((self.dest/'bink').exists())
    def test_plan_keeps_the_movies(self):
        """the Apple TV's upload with movies: no plan until the bink directory has arrived; then the plan keeps the
        intro and credits, and an image holding only the plan imports them"""
        payloads=fixture(self.image,movies=self.MOVIES)
        whole=self.image.read_bytes()
        self.assertEqual(self.plan(42*2048),[])
        ranges=self.plan(43*2048)
        self.assertTrue(ranges)
        sparse=bytearray(len(whole))
        for a,b in ranges:sparse[a:b]=whole[a:b]
        self.image.write_bytes(sparse)
        result=self.invoke('consume',self.image,self.dest)
        self.assertEqual(result.returncode,0,result.stdout)
        self.assertEqual(sorted(path.name for path in (self.dest/'bink').iterdir()),['credits.bik','intro.bik','intro_de.bik'])
        for name in ('intro.bik','credits.bik','intro_de.bik'):
            self.assertEqual(payloads['bink/'+name],(self.dest/'bink'/name).read_bytes())
        for name in NAMES:self.assertEqual(payloads[name],(self.dest/'maps'/name).read_bytes())
    def test_damaged_movie_folder_still_imports(self):
        fixture(self.image,movies=self.MOVIES);self.patch(42*2048+13,b'\0');self.extract()
        self.assertFalse((self.dest/'bink').exists())
    def test_cancelled_movies_publish_nothing(self):
        fixture(self.image,movies=self.MOVIES);self.extract('canceled',cancel=3072*len(NAMES)+1)
        self.assertFalse((self.dest/'bink').exists())


class LimitTests(unittest.TestCase):
    """what an image can make an import write, for both readers of one (port/runtime/import_limits.h)"""
    def setUp(self):
        ImportTests.setUp(self);self.addCleanup(self.temp.cleanup)
    patch=ImportTests.patch;share=ImportTests.share;invoke=ImportTests.invoke;probe=PROBE
    COMMANDS={'apple':(PROBE,'extract'),'apple consuming':(PROBE,'consume'),'apple with movies':(MOVIE_PROBE,'extract'),
              'desktop':(LINUX_PROBE,)}
    def each_reader(self, check, folder=None):
        """runs `check` for each reader, with a destination of its own and run_import set"""
        for name,(probe,*command) in self.COMMANDS.items():
            with self.subTest(reader=name):
                self.dest=(folder or self.root)/name.replace(' ','-');self.dest.mkdir();self.probe=probe
                self.run_import=lambda:self.invoke(*command,self.image,self.dest)
                check()
    def written(self):
        return sum(path.stat().st_size for path in self.dest.rglob('*') if path.is_file())
    def refused(self, expect):
        result=self.run_import()
        self.assertEqual(result.returncode,1,result.stdout);self.assertIn(expect,result.stdout)
        self.assertEqual(list(self.dest.iterdir()),[],'something was written before the image was refused')
    def add_maps(self, names, sector, size, step=0):
        """adds maps to the fixture's folder, each of `size` bytes, the first at `sector` and the next `step` sectors on"""
        with self.image.open('rb') as f:f.seek(41*2048);table=bytearray(f.read(len(NAMES)*64))
        struct.pack_into('<H',table,(len(NAMES)-1)*64+2,len(table)//4)
        for i,name in enumerate(names):
            entry=bytearray(-(-(14+len(name))//4)*4)
            struct.pack_into('<HHIIBB',entry,0,0,(len(table)+len(entry))//4 if i+1<len(names) else 0,sector+i*step,size,0,len(name))
            entry[14:14+len(name)]=name.encode();table+=entry
        self.patch(4000*2048,table)
        self.patch(40*2048+4,struct.pack('<II',4000,len(table)))
    def test_many_names_on_the_same_bytes(self):
        """a small image whose maps are all the same megabyte does not write a hundred"""
        def check():
            fixture(self.image);self.share([],1<<20)
            self.add_maps([f'x{i}.map' for i in range(100)],300,1<<20)
            self.refused('damaged directory tree')
        self.each_reader(check)
    def test_too_many_files(self):
        def check():
            fixture(self.image);self.add_maps([f'{i}.map' for i in range(1100)],0,0)
            self.refused('too many files')
        self.each_reader(check)
    def test_overlapping_bytes_count_once(self):
        """bytes shared in part are bounded as those shared whole: each name starts a sector after the last"""
        def check():
            fixture(self.image);self.share([],1<<20)
            self.add_maps([f'x{i}.map' for i in range(100)],300,1<<19,step=1)
            self.refused('damaged directory tree')
        self.each_reader(check)
    def test_images_that_store_identical_files_once(self):
        """the game's own maps may all share their bytes, and so may a copy under another name"""
        def check():
            fixture(self.image);same=self.share(NAMES,1<<20)
            self.add_maps(['bloodgulch.map','wizard.map','mine.map'],300,1<<20)
            result=self.run_import()
            self.assertEqual(result.returncode,0,result.stdout)
            maps=sorted(path.name for path in (self.dest/'maps').iterdir())
            self.assertEqual(maps,sorted([*NAMES,'bloodgulch.map','wizard.map','mine.map']))
            for path in (self.dest/'maps').iterdir():self.assertEqual(path.read_bytes(),same,path.name)
        self.each_reader(check)
    def test_movies_that_ask_too_much_are_left_out(self):
        movies=[f'intro{i}.bik' for i in range(30)];fixture(self.image,movies=movies);self.patch(300*2048,bytes(1<<20))
        for i in range(30):self.patch(42*2048+i*64+4,struct.pack('<II',300,1<<20))
        self.probe=MOVIE_PROBE
        result=self.invoke('extract',self.image,self.dest)
        self.assertEqual(result.returncode,0,result.stdout);self.assertFalse((self.dest/'bink').exists())
    def test_mutated_directories_stay_within_the_bound(self):
        fixture(self.image);self.share(['b40.map'],1<<20);original=self.image.read_bytes();rng=random.Random(41)
        for n in range(30):
            data=bytearray(original)
            for _ in range(3):
                data[41*2048+rng.randrange(len(NAMES))*64+4+rng.randrange(8)]=rng.randrange(256)
            self.image.write_bytes(data)
            for name,(probe,*command) in self.COMMANDS.items():
                if command==['consume']:continue
                self.dest=self.root/f'{n}-{name}';self.dest.mkdir();self.probe=probe
                self.invoke(*command,self.image,self.dest)
                self.assertLessEqual(self.written(),len(NAMES)*len(data))
    def volume(self, megabytes):
        """a small disk of its own, unmounted when the test ends"""
        disk=self.root/'disk.dmg';mount=self.root/'disk'
        subprocess.run(['hdiutil','create','-quiet','-size',f'{megabytes}m','-fs','APFS','-volname','xiso-test',str(disk)],check=True)
        subprocess.run(['hdiutil','attach','-quiet','-nobrowse','-mountpoint',str(mount),str(disk)],check=True)
        self.addCleanup(subprocess.run,['hdiutil','detach','-quiet','-force',str(mount)],check=False)
        return mount
    def test_no_room(self):
        """an import that cannot fit is refused before it writes anything"""
        fixture(self.image);self.share(['b40.map'],24<<20);mount=self.volume(16)
        self.each_reader(lambda:self.refused('Check available storage'),mount)
    def test_consuming_needs_room_for_one_map(self):
        """an image on a disk that cannot hold its maps a second time still imports when it is used up on the way"""
        mount=self.volume(64);self.image=mount/'halo.xiso'
        fixture(self.image);maps=['a10.map','a30.map','b30.map','b40.map']
        for i,name in enumerate(maps):self.share([name],10<<20,sector=300+i*(10<<20)//2048)
        self.dest=mount/'out';self.dest.mkdir()
        self.assertEqual(self.invoke('extract',self.image,self.dest).returncode,1)
        result=self.invoke('consume',self.image,self.dest)
        self.assertEqual(result.returncode,0,result.stdout)
        for name in maps:self.assertEqual((self.dest/'maps'/name).stat().st_size,10<<20)

if __name__=='__main__':unittest.main()

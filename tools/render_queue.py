"""Run a validated sequence of independent CPU/DXR render jobs from JSON."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
FORBIDDEN_MULTI_OUTPUT_OPTIONS={'--light-mix','--motion','--sequence'}


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')


def sha256_file(path):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            digest.update(block)
    return digest.hexdigest()


def resolve_path(value,base):
    path=Path(value).expanduser()
    return (path if path.is_absolute() else base/path).resolve()


def write_report(path,report):
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile('w',encoding='utf-8',newline='\n',
                                     dir=path.parent,prefix=f'.{path.name}.',
                                     suffix='.tmp',delete=False) as stream:
        temp=Path(stream.name)
        json.dump(report,stream,indent=2,ensure_ascii=False)
        stream.write('\n')
    try:
        os.replace(temp,path)
    finally:
        if temp.exists():
            temp.unlink()


def load_jobs(manifest_path,cpu_exe,dxr_exe,report_path):
    raw=manifest_path.read_bytes()
    try:
        doc=json.loads(raw.decode('utf-8'))
    except (UnicodeDecodeError,json.JSONDecodeError) as exc:
        raise ValueError(f'invalid UTF-8 JSON manifest: {exc}') from exc
    if not isinstance(doc,dict) or doc.get('version')!=1 or not isinstance(doc.get('jobs'),list) or not doc['jobs']:
        raise ValueError('manifest must be an object with version 1 and a non-empty jobs array')
    base=manifest_path.parent
    exes={'cpu':cpu_exe.resolve(),'dxr':dxr_exe.resolve()}
    for backend,exe in exes.items():
        if not exe.is_file():
            raise ValueError(f'{backend} executable does not exist: {exe}')
    ids=set(); outputs=set(); planned=[]
    reserved={manifest_path.resolve(),report_path.resolve()}
    for index,item in enumerate(doc['jobs']):
        if not isinstance(item,dict):
            raise ValueError(f'jobs[{index}] must be an object')
        job_id=item.get('id')
        backend=item.get('backend')
        scene_value=item.get('scene')
        output_value=item.get('output')
        if not isinstance(job_id,str) or not job_id.strip() or job_id in ids:
            raise ValueError(f'jobs[{index}].id must be a unique non-empty string')
        ids.add(job_id)
        if not isinstance(backend,str) or backend not in exes:
            raise ValueError(f'jobs[{index}].backend must be cpu or dxr')
        if not isinstance(scene_value,str) or not isinstance(output_value,str):
            raise ValueError(f'jobs[{index}] requires string scene and output paths')
        scene=resolve_path(scene_value,base)
        output=resolve_path(output_value,base)
        if not scene.is_file():
            raise ValueError(f'job {job_id}: scene does not exist: {scene}')
        if any(type(item.get(key)) is not int or item[key]<minimum
               for key,minimum in (('spp',1),('seed',0),('depth',1))):
            raise ValueError(f'job {job_id}: spp/depth must be positive integers and seed must be non-negative')
        options=item.get('options',[])
        if not isinstance(options,list) or any(not isinstance(arg,str) or '\0' in arg for arg in options):
            raise ValueError(f'job {job_id}: options must be an array of strings without NUL bytes')
        if any(arg.split('=',1)[0] in FORBIDDEN_MULTI_OUTPUT_OPTIONS for arg in options):
            raise ValueError(f'job {job_id}: multi-output modes are not supported by this queue (light-mix/motion/sequence)')
        output_json=Path(str(output)+'.json')
        for target in (output,output_json):
            key=target.resolve()
            if key in reserved or key in outputs:
                raise ValueError(f'job {job_id}: output path collision: {target}')
            outputs.add(key)
            if target.exists() or target.is_symlink():
                raise ValueError(f'job {job_id}: refusing to overwrite existing output: {target}')
        planned.append({'id':job_id,'backend':backend,'scene':scene,'output':output,
            'spp':item['spp'],'seed':item['seed'],'depth':item['depth'],
            'options':options,'exe':exes[backend]})
    if report_path.resolve() in outputs:
        raise ValueError('report path collides with a job output')
    if report_path.exists() or report_path.is_symlink():
        raise ValueError(f'refusing to overwrite existing queue report: {report_path}')
    return hashlib.sha256(raw).hexdigest(),planned


def command_for(job):
    return [str(job['exe']),str(job['scene']),str(job['output']),str(job['spp']),
            str(job['seed']),str(job['depth']),*job['options']]


def run_queue(jobs,manifest_path,manifest_hash,report_path,stop_on_error=False):
    report={'version':1,'manifest':str(manifest_path),'manifest_sha256':manifest_hash,
        'started_utc':utc_now(),'updated_utc':utc_now(),'status':'running',
        'jobs':[{'id':job['id'],'backend':job['backend'],'scene':str(job['scene']),
                 'output':str(job['output']),'status':'queued','command':command_for(job)}
                for job in jobs]}
    write_report(report_path,report)
    failed=False
    for index,(job,entry) in enumerate(zip(jobs,report['jobs']),start=1):
        if failed and stop_on_error:
            entry['status']='skipped'; entry['error']='stopped after a previous job failed'
            report['updated_utc']=utc_now(); write_report(report_path,report)
            continue
        entry['status']='running'; entry['started_utc']=utc_now()
        report['updated_utc']=utc_now(); write_report(report_path,report)
        start=time.perf_counter()
        try:
            result=subprocess.run(command_for(job),cwd=ROOT,capture_output=True,
                                  text=True,encoding='utf-8',errors='replace',check=False)
            entry['return_code']=result.returncode
            entry['stdout_tail']=result.stdout[-4000:]
            entry['stderr_tail']=result.stderr[-4000:]
            output_json=Path(str(job['output'])+'.json')
            if result.returncode==0 and job['output'].is_file() and output_json.is_file():
                entry['status']='completed'
                entry['output_sha256']=sha256_file(job['output'])
                entry['metadata_sha256']=sha256_file(output_json)
            else:
                entry['status']='failed'
                if result.returncode==0:
                    entry['error']='renderer exited successfully but output PFM or metadata JSON is missing'
                failed=True
        except OSError as exc:
            entry['status']='failed'; entry['error']=str(exc); failed=True
        entry['finished_utc']=utc_now()
        entry['duration_ms']=(time.perf_counter()-start)*1000
        report['updated_utc']=utc_now(); write_report(report_path,report)
        print(f"[{index}/{len(jobs)}] {job['id']}: {entry['status']}"
              + (f" ({entry['duration_ms']:.1f} ms)" if 'duration_ms' in entry else ''),flush=True)
        if entry['status']=='failed':
            failed=True
    report['status']='failed' if failed else 'completed'
    report['finished_utc']=utc_now(); report['updated_utc']=report['finished_utc']
    write_report(report_path,report)
    return 1 if failed else 0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest',type=Path)
    parser.add_argument('--cpu-exe',type=Path,default=ROOT/'build/rt_render.exe')
    parser.add_argument('--dxr-exe',type=Path,default=ROOT/'build/rt_dxr.exe')
    parser.add_argument('--report',type=Path)
    parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--stop-on-error',action='store_true')
    args=parser.parse_args()
    manifest=args.manifest.expanduser().resolve()
    if not manifest.is_file():
        parser.error(f'manifest does not exist: {manifest}')
    report=args.report.expanduser().resolve() if args.report else manifest.with_name(manifest.stem+'.queue-report.json')
    try:
        manifest_hash,jobs=load_jobs(manifest,args.cpu_exe.expanduser(),args.dxr_exe.expanduser(),report)
    except (OSError,ValueError) as exc:
        parser.error(str(exc))
    if args.dry_run:
        print(json.dumps([{'id':job['id'],'backend':job['backend'],'command':command_for(job)}
                          for job in jobs],indent=2))
        return 0
    return run_queue(jobs,manifest,manifest_hash,report,args.stop_on_error)


if __name__=='__main__':
    raise SystemExit(main())

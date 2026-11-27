"""Write local demo tokens to an ignored Postman environment file."""
import json
from src.auth import mint
from src.config import ROOT, load_settings

if __name__=='__main__':
    settings=load_settings()
    env=json.loads((ROOT/'postman/environment.json').read_text())
    env['name']='Customer Support - local demo'
    for item in env['values']:
        if item['key'].endswith('Token'):
            item['value']=mint(settings,item['key'].removesuffix('Token'))
    target=ROOT/'data/postman-local.environment.json'
    target.write_text(json.dumps(env,indent=2)+'\n')
    target.chmod(0o600)
    print('Created data/postman-local.environment.json inside the container. See README for the copy command.')

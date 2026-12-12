
import os
import subprocess
import json
import re
import shutil
import sqlite3
from datetime import datetime
import requests

# import xml.etree.ElementTree as ET
# from copy import deepcopy
# from pathlib import Path

import yaml
try:
    from yaml import CLoader as Loader
except ImportError:
    from yaml import Loader

from framework.init_main import Framework
FRAMEWORK = Framework.get_instance()
SystemModelSetting = FRAMEWORK.SystemModelSetting

from .setup import P

ModelSetting = P.ModelSetting
logger = P.logger


urls = []
providers = ['KT', 'LG', 'SK', 'DAUM', 'NAVER', 'WAVVE', 'TVING', 'SPOTV']
priority = ['WAVVE', 'TVING', 'SPOTV', 'KT', 'LG', 'SK', 'DAUM', 'NAVER']

        

def _norm_channel_name(s):
    s = str(s).lower()
    s = re.sub(r"[\s\-_+·.]", "", s)
    s = re.sub(r"(uhd|fhd|hd)$", "", s)
    return s


def _parse_epg_id(epg_id):
    if not epg_id or "." not in str(epg_id):
        return None
    sid, prov = str(epg_id).rsplit(".", 1)
    prov = prov.upper()
    if prov == "LGU":
        prov = "LG"
    return sid, prov

class M3uParser:
    def __init__(self, text):
        self.text = text
        self.tracks = []


    def readM3u(self):
        self.readAllLines()
        self.parseFile()
        return self.tracks


    def readAllLines(self):
        self.lines = self.text.splitlines()
        # logger.info(self.lines)
        # logger.info(len(self.lines))
        return len(self.lines)


    def parseFile(self):
        numLine = len(self.lines)
        for n in range(numLine):
            line = self.lines[n]
            if line[0] == "#":
                self.manageLine(n)


    def manageLine(self, n):
        lineInfo = self.lines[n]
        lineLink = self.lines[n+1]
        if lineInfo != "#EXTM3U":
            m = re.search("tvg-id=\"(.*?)\"", lineInfo)
            id = m.group(1)
            m = re.search("tvg-name=\"(.*?)\"", lineInfo)
            name = m.group(1)
            m = re.search("tvg-logo=\"(.*?)\"", lineInfo)
            logo = m.group(1)
            m = re.search("group-title=\"(.*?)\"", lineInfo)
            group = m.group(1)
            m = re.search("tvg-chno=\"(.*?)\"", lineInfo)
            chno = m.group(1)
            m = re.search("tvh-chnum=\"(.*?)\"", lineInfo)
            chnum = m.group(1)
            m = re.search("[,](?!.*[,])(.*?)$", lineInfo)
            title = m.group(1)
            # logger.debug(id+"||"+name+"||"+logo+"||"+group+"||"+chno+"||"+chnum+"||"+title)
            
            track = {
                "title": title,
                "tvg-name": name,
                "tvg-ID": id,
                "tvg-logo": logo,
                "tvg-group": group,
                "tvg-chno": chno,
                "tvg-chnum": chnum,
                "titleFile": os.path.basename(lineLink),
                "link": lineLink
            }
            self.tracks.append(track)


def get_m3u_channels(m3u_url) -> list:
    channel_names = []
    try:
        response = requests.get(m3u_url, timeout=30)
        # logger.info(f'get_m3u_channels() : {response.status_code} / {response.reason}')
        response.raise_for_status()
        channel_names += [track['tvg-name'] for track in M3uParser(response.text).readM3u()]
        return channel_names
    except requests.exceptions.HTTPError:
        raise
    except Exception:
        logger.exception(f'm3u 로부터 채널 이름을 가져오는 중 예외: {m3u_url}')
        

def make_directory(path):
    try:
        if not os.path.exists(path):
            os.makedirs(path)
    except OSError:
        logger.exception(f"Error: Failed to make the {path}.")


def delete_directory(path):
    try:
        if os.path.exists(path):
            shutil.rmtree(path)
            ModelSetting.set('epg_updated_time', '')
            logger.info(f"설정 폴더 삭제 : {path}")
        else:
            logger.info(f"폴더가 없습니다 : {path}")
    except OSError:
        logger.exception(f"Error: Failed to delete the {path}.")


def delete_file(path):
    try:
        if os.path.exists(path):
            os.remove(path)
            P.logger.info(f"파일 삭제 : {path}")
    except OSError:
        logger.exception(f"Error: Failed to delete the {path}.")


def load_json(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e: 
        logger.exception(f'Exception:{str(e)}')


def save_json(path, json_data):
    try:
        with open(path, 'w', encoding='utf-8') as f:
            txt = json.dumps(json_data, ensure_ascii=False, indent=2)
            txt = re.sub(r",\n\s{8}\"", ', "', txt)
            txt = re.sub(r"\s{6}{\s+(.*)\s+}", r"      { \g<1> }", txt)
            f.write(txt)
    except Exception as e: 
        logger.exception(f'Exception:{str(e)}')


def load_yaml(file):
    try:
        return yaml.load(file, Loader=Loader)
    except TypeError:
        with open(file, "r", encoding='utf-8') as fp:
            return yaml.load(fp, Loader=Loader)


def get_wavve_proxy() -> str:  
    try:      
        support_site = FRAMEWORK.PluginManager.get_plugin_instance('support_site')
        use_proxy = support_site.ModelSetting.get_bool('site_wavve_use_proxy')
        proxy_url = support_site.ModelSetting.get('site_wavve_proxy_url')
        return use_proxy and proxy_url or ""    
    except Exception as e:
        logger.exception(f"get_wavve_proxy : {str(e)}")


def print_log(line):
    pattern = "([0-9]+)/*([0-9]+)/*([0-9]+)\s*([0-9]+):*([0-9]+):*([0-9]+)\s"
    try:
        # logger.error(line[:].strip()) 
        if re.search(pattern, line) == None:
            logger.error(line[:].strip())                 
        else:           
            logger.info(line[29:].strip())        
    except Exception as e:
        logger.exception(f"Exception: {str(e)}")


class MYEPG:

    @classmethod
    def epg_update_script(cls):
        try:
            logger.info('epg_update_script start()')
            cls._ensure_epg2xml_tving_patch()
            
            plugin_path = os.path.dirname(__file__)
            file_folder_path = os.path.join(plugin_path, 'file')
            epg2xml_json_path = os.path.join(file_folder_path, 'epg2xml.json')
            channel_json_path = os.path.join(file_folder_path, 'Channel.json') 
            xmltv_xml_path = os.path.join(file_folder_path, 'xmltv.xml')

            # delete_directory(file_folder_path)
            make_directory(file_folder_path)
            cls.check_epg2xml(epg2xml_json_path)  

            cls.set_wavve_providers(epg2xml_json_path)
            cls.update_channels(epg2xml_json_path, channel_json_path)
            
            if cls.check_channels(channel_json_path):
                cls.set_my_channels(epg2xml_json_path, channel_json_path)
                delete_file(xmltv_xml_path)
                cls.make_xmltv(epg2xml_json_path, channel_json_path, xmltv_xml_path)                
            else:
                logger.error('No channel.json file')

            logger.info('epg_update_script() end')
        except requests.exceptions.HTTPError:
            raise          
        except Exception as e: 
            logger.exception(f'Exception:{str(e)}')


    @classmethod
    def set_wavve_providers(cls, epg2xml_path):
        try:
            logger.info('set_wavve_providers() start')
            epg2xml_json = load_json(epg2xml_path)

            if 'WAVVE' in epg2xml_json.keys():
                if ModelSetting.get_bool('block_wavve'):
                    epg2xml_json['WAVVE']['ENABLED'] = False
                    epg2xml_json['WAVVE']['HTTP_PROXY'] = None
                    epg2xml_json['WAVVE']['MY_CHANNELS'] = []
                    if 'WAVVE' in providers: providers.remove('WAVVE')
                    if 'WAVVE' in priority: priority.remove('WAVVE')
                else:
                    epg2xml_json['WAVVE']['ENABLED'] =  True                            
                    epg2xml_json['WAVVE']['HTTP_PROXY'] = proxy if (proxy := get_wavve_proxy()) != '' else None
                    epg2xml_json['WAVVE']['MY_CHANNELS'] = []
                    if 'WAVVE' not in providers: providers.insert(5, 'WAVVE')
                    if 'WAVVE' not in priority: priority.insert(0, 'WAVVE')

            save_json(epg2xml_path, epg2xml_json)

            logger.info('set_wavve_providers() end')
        except Exception as e: 
            logger.exception(f'Exception:{str(e)}')




    @classmethod
    def _ensure_epg2xml_tving_patch(cls):
        """epg2xml 티빙 provider 방어 패치를 생성 전에 적용한다.
        컨테이너 재생성으로 패키지가 초기화돼도 매 실행마다 다시 적용된다.
        응답이 JSON 객체가 아니면 전체 생성을 죽이지 않고 그 구간만 건너뛴다."""
        try:
            import importlib.util
            spec = importlib.util.find_spec('epg2xml.providers.tving')
            if not spec or not spec.origin:
                return
            with open(spec.origin, 'r', encoding='utf-8', newline='') as f:
                src = f.read()
            if 'isinstance(_data, dict)' in src:
                return
            old = (
                '            _data = self.request(url=url, params=params, **kwargs)\n'
                '            if _data["header"]["status"] != 200:\n'
                '                raise requests.exceptions.RequestException\n'
                '            _results.extend(_data["body"]["result"])\n'
                '            if _data["body"]["has_more"] == "Y":'
            )
            new = (
                '            _data = self.request(url=url, params=params, **kwargs)\n'
                '            if not isinstance(_data, dict) or "header" not in _data or "body" not in _data:\n'
                '                break\n'
                '            if _data["header"].get("status") != 200:\n'
                '                raise requests.exceptions.RequestException\n'
                '            _results.extend(_data["body"].get("result") or [])\n'
                '            if _data["body"].get("has_more") == "Y":'
            )
            # CRLF 파일이면 줄바꿈을 맞춰 치환
            if old not in src and old.replace('\n', '\r\n') in src:
                old = old.replace('\n', '\r\n')
                new = new.replace('\n', '\r\n')
            if old not in src:
                logger.error('epg2xml 티빙 패치 대상 코드를 찾지 못했습니다.')
                return
            with open(spec.origin, 'w', encoding='utf-8', newline='') as f:
                f.write(src.replace(old, new, 1))
            logger.info('epg2xml 티빙 방어 패치 적용 완료')
        except Exception as e:
            logger.exception(f'epg2xml 티빙 패치 실패: {e}')

    @classmethod
    def _tvh_allowlist(cls, channel_json):
        """tvh_m3u_plugin의 매칭 정보(match.json·override·채널 목록)로
        수집할 제공사 채널(ServiceId) 집합을 만든다.
        매칭된 채널 + 수동 지정 + 이름이 같은 예비 후보(채널당 제공사 최대 2곳)."""
        import os as _os
        match_path = (ModelSetting.get('tvh_match_json_path') or '').strip() or '/data/ff_tvh_m3u_epg_cache/myepg_tvh.match.json'
        db_path = (ModelSetting.get('tvh_plugin_db_path') or '').strip() or '/data/db/tvh_m3u_plugin.db'
        allow = {p: set() for p in providers}
        names = []

        def _add(epg_id):
            parsed = _parse_epg_id(epg_id)
            if not parsed:
                return
            sid, prov = parsed
            if prov in allow and any(str(c.get('ServiceId')) == sid for c in channel_json.get(prov, {}).get('CHANNELS', [])):
                allow[prov].add(sid)

        try:
            if _os.path.exists(match_path):
                match = load_json(match_path)
                for row in match.get('rows', []):
                    if row.get('channel_name'):
                        names.append(row['channel_name'])
                    if row.get('matched') and row.get('source_channel_id'):
                        _add(row['source_channel_id'])
        except Exception as e:
            logger.exception(f'tvh match.json 읽기 실패: {e}')
        try:
            if _os.path.exists(db_path):
                con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
                try:
                    for (epg_id,) in con.execute("select epg_id from ff_tvh_m3u_epg_override"):
                        _add(epg_id)
                    for (name,) in con.execute("select name from ff_tvh_m3u_channel where enabled=1"):
                        if name:
                            names.append(name)
                finally:
                    con.close()
        except Exception as e:
            logger.exception(f'tvh 플러그인 DB 읽기 실패: {e}')

        if not names:
            return None
        # 예비 후보: 이름이 같은 제공사 채널, 채널당 제공사 최대 2곳
        order = {'SK': 0, 'LG': 1, 'KT': 2, 'WAVVE': 3, 'TVING': 4, 'DAUM': 5, 'NAVER': 6, 'SPOTV': 7}
        by_norm = {}
        for prov in providers:
            for c in channel_json.get(prov, {}).get('CHANNELS', []):
                by_norm.setdefault(_norm_channel_name(c.get('Name', '')), []).append((prov, str(c.get('ServiceId'))))
        for name in dict.fromkeys(names):
            key = _norm_channel_name(name)
            cands = by_norm.get(key, [])
            covered = {p for p, sid in cands if sid in allow.get(p, set())}
            budget = max(0, 2 - len(covered))
            rest = sorted([(order.get(p, 9), p, sid) for p, sid in cands if sid not in allow.get(p, set())])
            for _, prov, sid in rest[:budget]:
                allow[prov].add(sid)
        return allow

    @classmethod
    def set_my_channels(cls, epg2xml_path, channel_path):
        try:
            logger.info('set_my_channels() start')
            epg2xml_json = load_json(epg2xml_path)
            channel_json = load_json(channel_path)

            if ModelSetting.get_bool('use_tvh_channels'):
                # tvh_m3u_plugin 채널 목록 기준으로 수집 채널 축소
                allow = cls._tvh_allowlist(channel_json)
                if allow and sum(len(v) for v in allow.values()) > 0:
                    for provider in providers:
                        if ModelSetting.get_bool(provider):
                            epg2xml_json[provider]['MY_CHANNELS'] = [
                                c for c in channel_json[provider]['CHANNELS']
                                if str(c.get('ServiceId')) in allow.get(provider, set())
                            ]
                        else:
                            epg2xml_json[provider]['MY_CHANNELS'] = []
                    logger.info('tvh 채널 기준 수집: ' + ', '.join(
                        f"{p} {len(epg2xml_json[p]['MY_CHANNELS'])}" for p in providers))
                else:
                    logger.error('tvh 허용 목록을 만들 수 없어 기존 방식으로 생성합니다.')
                    for provider in providers:
                        if ModelSetting.get_bool(provider):
                            epg2xml_json[provider]['MY_CHANNELS'] = channel_json[provider]['CHANNELS']
                        else:
                            epg2xml_json[provider]['MY_CHANNELS'] = []
            elif not ModelSetting.get_bool('use_alive_m3u'):
                # 기존 방식 
                for provider in providers:
                    # logger.info(f'{provider} : {ModelSetting.get_bool(provider)}')
                    if ModelSetting.get_bool(provider):
                        epg2xml_json[provider]['MY_CHANNELS'] = channel_json[provider]['CHANNELS']
                    else:
                        epg2xml_json[provider]['MY_CHANNELS'] =[]
            else:
                # 2024-01-30 alive m3u 채널명으로 추가
                for provider in providers:
                    epg2xml_json[provider]['MY_CHANNELS'] = []
                    # logger.info(f'reset_my_channels() : {provider}')
                    
                url = ModelSetting.get('alive_m3uall_url').strip()
                # logger.info(url)
                m3u_channels = []
                m3u_channels = get_m3u_channels(url)

                # 중복제거  
                # (ex: MBN, TV CHOSUN, 채널A, 연합뉴스TV, YTN, SBS Biz, SBS M, MBN 플러스, LIFETIME, ANIBOX ...)
                m3u_channels = list(dict.fromkeys(m3u_channels))   
                # logger.info(m3u_channels)

                for p in priority:
                    for channel in channel_json[p]['CHANNELS']:
                        for channel_name in m3u_channels:
                            if channel['Name'] == channel_name:
                                # logger.info(f"priority: {p} : {channel_name}")
                                epg2xml_json[p]['MY_CHANNELS'].append(channel)
                                m3u_channels.remove(channel_name)

                logger.info(f'EPG 정보 없는 채널 : {m3u_channels}')


            save_json(epg2xml_path, epg2xml_json)
            
            logger.info('set_my_channels() end')
        except requests.exceptions.HTTPError:
            raise            
        except Exception as e: 
            logger.exception(f'Exception:{str(e)}')


    @classmethod
    def add_ids_to_missing_channel(cls, key, value, epg2xml_list, channel_list):
        try: 
            for p in priority:
                for channel in channel_list[p]['CHANNELS']:
                    if channel['Name'] == value:        # EBS2, KBS1, KBS2
                        channel['Id'] = key             # EBS 2, 1TV, 2TV
                        logger.info(channel)
                        epg2xml_list[p]['MY_CHANNELS'].append(channel)
                        return 
        except Exception as e: 
            logger.exception(f'Exception: {str(e)}')


    @classmethod
    def check_epg2xml(cls, epg2xml_path):
        try: 
            if not os.path.exists(epg2xml_path):  
                logger.info(f'checkEpg2xml {epg2xml_path} 생성')
                cls.make_epg2xml(epg2xml_path)
        except Exception as e: 
            logger.exception(f'Exception: {str(e)}')


    @classmethod
    def check_channels(cls, channel_path):
        try:
            if os.path.exists(channel_path):
                return True
            else:
                return False
        except Exception as e:
            logger.exception(f"Exception: {str(e)}")
        

    @classmethod
    def make_epg2xml(cls, epg2xml_path):
        logger.info("make_epg2xml() start")

        # os.chdir(os.path.join(os.path.dirname(__file__), 'epg2xml'))
        # command = ['python', '-m', 'epg2xml', 'run', '--config', epg2xml_path, '--parallel']
        command = ['epg2xml', 'run', '--config', epg2xml_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

        logger.info('make_epg2xml() end')


    @classmethod
    def update_channels(cls, epg2xml_path, channel_path):
        P.logger.info('update_channels() start')

        # os.chdir(os.path.join(os.path.dirname(__file__), 'epg2xml'))
        # command = ['python', '-m', 'epg2xml', 'update_channels', '--config', epg2xml_path, '--channelfile', channel_path, '--parallel']
        command = ['epg2xml', 'update_channels', '--config', epg2xml_path, '--channelfile', channel_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

        P.logger.info('update_channels() end')


    @classmethod
    def make_xmltv(cls, epg2xml_path, channel_path, xml_path):
        logger.info('make_xmltv() start')

        # os.chdir(os.path.join(os.path.dirname(__file__), 'epg2xml'))
        # command = ['python', '-m', 'epg2xml', 'run', '--config', epg2xml_path, '--channelfile', channel_path, '--xmlfile', xml_path, '--parallel']
        command = ['epg2xml', 'run', '--config', epg2xml_path, '--channelfile', channel_path, '--xmlfile', xml_path, '--parallel']
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
            for line in proc.stderr:
                print_log(line)

            ModelSetting.set('epg_updated_time', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))

        logger.info('make_xmltv() end')

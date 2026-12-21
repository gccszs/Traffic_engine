from pathlib import Path
r = Path(__file__).resolve().parents[2]
s=(r/'simulationengine/OpeHandle.cpp').read_bytes().decode('latin1')
f=s[s.index('\tstd::string Offline2OnlineOpe('):s.index('\n\tvoid ClearSimOpeEnv')]
t='''#include <boost/json/src.hpp>
#include <sstream>
#include <iomanip>
#include <vector>
#include <algorithm>
#include <cctype>
#include <cassert>
'''+f+'''
int main() {
 assert(Offline2OnlineOpe("").empty());
 assert(Offline2OnlineOpe("setmainplugin").empty());
 assert(Offline2OnlineOpe("setroad").empty());
 assert(Offline2OnlineOpe("setdelay 1x").empty());
 assert(Offline2OnlineOpe("setdelay -1").empty());
 assert(Offline2OnlineOpe("setdelay 999999999999999").empty());
 assert(Offline2OnlineOpe("changesimmode INVALID").empty());
 auto j=boost::json::parse(Offline2OnlineOpe("setroad \\\"road file.xml\\\""));
 assert(j.at("data").at("File").as_string()=="road file.xml");
 j=boost::json::parse(Offline2OnlineOpe("setdelay 12"));
 assert(j.at("data").at("Delay").as_int64()==12);
 j=boost::json::parse(Offline2OnlineOpe("START"));
 assert(j.at("ope").as_string()=="start");
 j=boost::json::parse(Offline2OnlineOpe("setmainplugin cf example"));
 assert(j.at("data").at("ConType").as_string()=="cf");
}
'''
(r/'tests/control/generated_commands.cpp').write_text(t,encoding='utf8')

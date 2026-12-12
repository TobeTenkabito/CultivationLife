/* A replayable tour of existing views. It never submits a game command. */
(() => {
  const $=s=>document.querySelector(s);
  const compact=()=>!!window.GameNavigation?.isCompact();
  const pixel=()=>document.documentElement.dataset.visual==='pixel';
  const opened=name=>!!$(`#${name}-card`)?.classList.contains('panel-open');
  const reveal=name=>window.GameNavigation?.reveal(name);
  const panel=(name,title,text)=>({target:`[data-panel-target="${name}"]`,title,text,click:true,prepare:()=>reveal(name),complete:()=>opened(name)});
  const close=name=>({target:`#${name}-toggle`,context:name,title:'回到主界面',text:'请点击高亮的“关闭”，返回主界面。关闭窗口不会离开当前地点。',click:true,complete:()=>!opened(name)});
  function resolve(key){
    const mobile=compact();
    const steps={
      ui_welcome:{target:'#action-heading',title:'界面导览',text:'跟随高亮提示查找常用功能。导览期间，角色状态、时间和奖励保持原样。随时可以暂停，之后从新手教程继续。',read:true},
      ui_identity:{target:'.hud-identity',title:'人物入口在这里',text:'请点人物铭牌。境界、寿元和常用资源集中在这里，详细属性、功法与衣橱在人物详情中。',click:true,complete:()=>$('#player-details-dialog').open},
      ui_details:{target:'#root-efficiency',context:'details',title:'详情里找功法与成长',text:'这里可以核对资质、功法配置、炼体和神识。学会功法之后还需要配置；人物外观可从立绘旁的衣橱入口调整。',read:true},
      ui_close_identity:{target:'[data-close-dialog="player-details-dialog"]',context:'details',title:'返回主界面',text:'请关闭人物详情。接下来认识主界面的行动分类。',click:true,complete:()=>!$('#player-details-dialog').open},
      ui_actions:{target:'.action-tabs',title:'行动分成三栏',text:'日常修行、历练与生计、斗法与狩猎各有一栏。旁边的行动单位影响实际耗时；普通行动可能推进多年，按下前先看费用、时间和条件。',read:true},
      ui_living:{target:'#tab-living',title:'切换到历练与生计',text:'点“历练与生计”，查看探幽寻宝、坊市委托和下山游历。',click:true,complete:()=>$('#action-card').dataset.selectedCategory==='living'},
      ui_daily:{target:'#tab-daily',title:'回到日常修行',text:'切回“日常修行”，查看修炼和突破的入口。',click:true,complete:()=>$('#action-card').dataset.selectedCategory==='daily'},
      ui_scenery:{target:pixel()?'#pixel-place-name':'#player-hud',title:pixel()?'绘景和地点信息':'当前位置与状态',text:pixel()?(mobile?'手机将绘景收在页首“展开山海绘景”按钮中。这里展示当前地点、天地气息与当地建筑；查看绘景不会移动。':'修行区下方的绘景展示当前地点、天地气息和当地建筑。“行程与势力”可打开地图；查看绘景不会移动。'):'页首显示人物和常用状态。设置中可开启新版界面；导览会按你当前使用的布局指引入口。',read:true,
        prepare:()=>{if(pixel()&&compact()){const button=$('#pixel-scenery-toggle');if(button&&!button.hidden&&!button.disabled&&!$('#pixel-scenery-drawer').open)button.click();}}},
      ui_navigation:{target:mobile?'#navigation-bar':'.left-dock',title:mobile?'底栏的六个分类':'侧栏单字就是功能入口',text:mobile?'底栏依次是常用、修行、百艺、经营、同道、诸界。点分类展开目录，搜索会查找全部已开放功能。':'左右侧栏放置功能入口。鼠标悬停或键盘聚焦可看全名；左侧有行囊等常用功能，右侧有宗门、地图等。设置中可以让名称始终显示。',read:true},
      ui_directory:mobile?{target:'[data-navigation-category="craft"]',title:'打开百艺分类',text:'点底栏“百艺”，查找行囊。',click:true,complete:()=>GameNavigation.isOpen()}:
        panel('inventory','打开行囊','点左侧“行囊”查看随身物品。'),
      ui_search:mobile?{target:'#navigation-search',title:'找不到时，搜名字',text:'请在搜索框输入“行囊”。搜索范围包括所有已开放的分类。',input:true,prepare:()=>{if(!GameNavigation.isOpen())GameNavigation.open('craft');},complete:()=>$('#navigation-search').value.trim()==='行囊'}:
        {target:'#inventory-card h2',context:'inventory',title:'行囊分类',text:'在行囊中按分类查看物品和用途。桌面侧栏可直接打开，手机则通过底栏分类进入。',read:true},
      ui_inventory:mobile?{target:'[data-panel-target="inventory"]',title:'从搜索结果打开',text:'请点搜索结果中的“行囊”。点功能旁的星标可将它加入“常用”，最多八项。',click:true,prepare:()=>{if(!GameNavigation.isOpen())GameNavigation.reveal('inventory');},complete:()=>opened('inventory')}:
        {target:'#inventory-card h2',context:'inventory',title:'行囊与物品',text:'资源、装备与玉简都有各自用途。配置主修请到人物详情的「修持」页。',read:true},
      ui_close_inventory:close('inventory'),
      ui_map:panel('map','远行前先打开地图',mobile?'“诸界”分类里有地图。请点高亮入口，查看当前位置与路线。':'请点右侧“地图”。在这里查看当前位置、路线和势力信息。'),
      ui_roads:{target:'#map-current',context:'map',title:'当前位置与路线',text:'这里标出当前位置。可在名录和地图之间切换。选好路线后，先查看通行条件和耗时，再决定是否启程。',read:true},
      ui_close_map:close('map'),
      ui_heavens:panel('heavens','诸天玩法也有统一入口',mobile?'“诸界”中还有“诸天”。请打开它，认识见闻、行程与开拓入口。':'请打开侧栏的“诸天”，认识见闻、行程与开拓入口。'),
      ui_heavens_info:{target:'#heavens-card h2',context:'heavens',title:'见闻、行程与跨界开拓',text:'诸天窗口按栏目整理情报与玩法；“诸界”栏目中可查看跨界开拓。通行需满足当前身份、地点、经费和路线条件。',read:true},
      ui_close_heavens:close('heavens'),
      ui_settings:panel('settings','设置与帮助都在这里',mobile?'请从“常用”目录打开“设置”。主题、存档和教程都能在这里找到。':'请点设置入口。主题、存档和教程都能在这里找到。'),
      ui_appearance:{target:'#settings-card .settings-appearance h3',context:'settings',title:'新版配色与侧栏名称',text:'在这里切换松风笺和月下青岚，也可以选择是否显示侧栏名称。',read:true},
      ui_save:{target:'.settings-save-transfer h3',context:'settings',title:'自动保存与存档码',text:'进度会自动保存。这里可导出当前存档，或导入另一份存档；导出码用于备份与跨设备续玩。',read:true},
      ui_handbook:{target:'#tutorial-handbook summary',title:'忘记规则时查百科',text:'请展开一篇修行指南。上方还可按关键词和分类检索；内容会结合当前已加载的玩法显示。',context:'settings',click:true,complete:hit=>hit.parentNode.open},
      ui_finish:{target:'#setting-tutorial-open',context:'settings',title:'界面导览完成',text:'在“新手教程”中可以重看导览。选择“修行实践引导”，即可练习修炼、探宝、拜师和入门。',read:true},
    };
    return steps[key];
  }
  const keys=['ui_welcome','ui_identity','ui_details','ui_close_identity','ui_actions','ui_living','ui_daily','ui_scenery','ui_navigation','ui_directory','ui_search','ui_inventory','ui_close_inventory','ui_map','ui_roads','ui_close_map','ui_heavens','ui_heavens_info','ui_close_heavens','ui_settings','ui_appearance','ui_save','ui_handbook','ui_finish'];
  window.TutorialInterface={resolve,keys:()=>{const entry=$('[data-panel-target="heavens"]');return keys.filter(key=>!key.includes('heavens')||entry&&!entry.matches('.hidden,.spatial-unavailable'));}};
})();

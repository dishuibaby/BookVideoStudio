const themes = {
  历史厚重: /历史|王朝|皇帝|天下|朝廷|帝国|战国|三国|将军|江山/g,
  悲情宿命: /命运|悲剧|宿命|含冤|绝望|悲惨|牺牲|诀别|离世|陨落/g,
  温暖怀旧: /父亲|母亲|爷爷|奶奶|故乡|童年|回忆|老家|外婆|家乡|亲情/g,
  情感遗憾: /爱情|离婚|婚姻|错过|分手|遗憾|思念|失恋|夫妻|初恋/g,
  治愈成长: /成长|治愈|内耗|焦虑|接纳|放下|自律|心理|情绪|和解/g,
  激昂逆袭: /逆袭|创业|崛起|翻身|突破|奋斗|成功|逆境|登顶|夺冠/g,
};

export function recommendPool(project) {
  const text = [project.title, project.draft_text || project.working_text].join(' ');
  const fallback = { culture: '历史厚重', picturebook: '温暖怀旧', folk: '温暖怀旧',
    inspiration: '激昂逆袭', emotion_books: '治愈成长', health: '治愈成长' };
  let best = fallback[project.category] || '';
  let high = 0;
  for (const [pool, pattern] of Object.entries(themes)) {
    const score = new Set(text.match(pattern)).size;
    if (score > high) {
      best = pool;
      high = score;
    }
  }
  return best;
}

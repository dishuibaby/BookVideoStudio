const SUBTITLE_FONTS = [
  { label: '剪映默认字体', value: 'default' },
  { label: '庞门正道粗书体（推荐）', value: '庞门正道粗书体' },
  { label: '优设标题黑', value: '优设标题黑' },
  { label: '庞门正道标题体', value: '庞门正道标题体' },
  { label: '优设标题圆', value: '优设标题圆' },
];

const ANIMATIONS = [
  '缩放', '缩放_II', '左拉镜', '右拉镜', '向左缩小', '向右缩小',
  '形变左缩', '形变右缩', '上下分割', '左右分割', '向左下降', '向右下降',
  '旋转缩小', '旋转上升', '翻转', '形变缩小', '回弹伸缩', '滑滑梯',
  '四格滑动', '百叶窗', '抖入放大',
].map((v) => ({ value: v, label: v.replace('_II', ' II') }));

const MOTIONS = [
  { value: 'zoom_in', label: '推近' },
  { value: 'zoom_out', label: '拉远' },
  { value: 'kenburns_up', label: '推近＋上抬' },
  { value: 'kenburns_down', label: '推近＋下压' },
  { value: 'pan_left', label: '左移' },
  { value: 'pan_right', label: '右移' },
];

export function jianyingOptions(settings) {
  return {
    subtitleFonts: settings?.subtitle_fonts || SUBTITLE_FONTS,
    animationOptions: settings?.dynamics_animations || ANIMATIONS,
    motionOptions: settings?.dynamics_motions || MOTIONS,
    textIntros: settings?.text_intros || [],
    textOutros: settings?.text_outros || [],
    textLoops: settings?.text_loops || [],
  };
}

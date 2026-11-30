// The coverage is the measured cmap of the 65-character annotated pilot export.
export const annotatedCaseFont = {
  source: import.meta.env.VITE_CASE_FONT_URL || '/__case_assets/annotated.ttf',
  filename: 'annotated.ttf',
  coveredCharacters: '一个为么了价作候决切包双和处多够她实对己希心惑我或所抵括斑斓时明是智最有望本深灵白的直看真眼睛睿穿能自芜荒血见解评话语质迷透那针魂',
  sampleText: '荒芜深处有希望\n我看见真实的自己',
}

export const unseenCaseFont = {
  source: '/__case_assets/unseen.ttf',
  filename: 'unseen.ttf',
  heading: '只含未见字的 TTF',
  coveredCharacters: '作多够抵是有望深灵白的自解评迷那',
  sampleText: '有望自解\n多作自评',
}

export const learnedPhotoCaseFont = {
  ...unseenCaseFont,
  source: '/__case_assets/learned-photo.ttf',
  filename: 'learned-photo.ttf',
  heading: '共享模型生成的未见字 TTF',
}

export const learnedV3PhotoCaseFont = {
  ...unseenCaseFont,
  source: '/__case_assets/learned-v3-photo.ttf',
  filename: 'learned-v3-photo.ttf',
  heading: '第三版共享模型的未见字 TTF',
}

export const componentCaseFont = {
  source: '/__case_assets/learned-v4-components.ttf',
  filename: 'learned-v4-components.ttf',
  heading: '偏旁迁移实测字体',
  coveredCharacters: '专倦偏充兜册动升吃吉咕喜嘛对席廊强役戮扼拾持掏揩搏撑攘昆杆杨极柠柿氖汝池溢炒然爷畅相盾筛绞编缠群职脓腥膀臃薪订训记豺遵醒钵镍震鹃',
  sampleText: '扼 拾 持 掏\n汝 池 溢 炒',
}

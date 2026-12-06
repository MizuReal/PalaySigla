// Variety mix readout: the headline variety, the per-class shares behind it, and
// the capture gate when the photo cannot support a share. Shares are counts of
// grains on one photo, never a purity or seed-certification figure.
import { StyleSheet, Text, View } from 'react-native'
import type { VarietyComposition } from '../../types/api'
import { COLORS, RADIUS, SPACING, TYPE } from '../../theme/designTokens'

const PERCENT = 100
const SHARE_DECIMALS = 0
const BAR_HEIGHT = 4

const EYEBROW = 'Variety'
const EXPERIMENTAL_LABEL = 'Experimental'
const EMPTY_HEADLINE = 'Not enough grains to call a variety'
const DEFINITION =
  'Share of the grains counted on this photo \u2014 an estimate, not a purity test.'
const EXPERIMENTAL_NOTE = 'Variety detection is still being validated.'

const GATE_MESSAGES: Record<string, string> = {
  too_few_grains: 'Too few grains were found to estimate a mix.',
  coverage_low: 'The sample covers too little of the photo.',
  coverage_high: 'The sample fills the frame. Spread it out so grains separate.',
  confidence_low: 'The detector was unsure about these grains.',
}

interface VarietySectionProps {
  variety: VarietyComposition
}

function formatShare(value: number): `${number}%` {
  return `${(value * PERCENT).toFixed(SHARE_DECIMALS)}%` as `${number}%`
}

function gateMessage(reasons: string[]): string | null {
  if (reasons.length === 0) {
    return null
  }
  return reasons.map((reason) => GATE_MESSAGES[reason] ?? reason).join(' ')
}

function VarietySection({ variety }: VarietySectionProps) {
  const showShares = variety.grains > 0
  const message = gateMessage(variety.review_reasons)
  const headline =
    showShares && variety.top_label !== null
      ? `${variety.top_label} \u2014 ${formatShare(variety.top_share)}`
      : EMPTY_HEADLINE

  return (
    <View style={styles.section}>
      <View style={styles.header}>
        <Text style={[TYPE.captionMd, styles.eyebrow]}>{EYEBROW}</Text>
        <View style={styles.chip}>
          <Text style={[TYPE.captionXs, styles.chipText]}>{EXPERIMENTAL_LABEL}</Text>
        </View>
      </View>

      <Text style={[TYPE.headingMd, styles.headline]} testID="variety-headline">
        {headline}
      </Text>

      {message !== null ? (
        <View style={styles.notice}>
          <Text style={[TYPE.captionSm, styles.noticeText]}>{message}</Text>
        </View>
      ) : null}

      {showShares ? (
        <View style={styles.shares}>
          {variety.shares.map((share) => (
            <View key={share.class_key} style={styles.shareRow}>
              <View style={styles.shareHeader}>
                <Text style={[TYPE.bodySm, styles.shareLabel]} numberOfLines={1}>
                  {share.label}
                </Text>
                <Text style={[TYPE.bodyStrong, styles.shareValue]}>
                  {formatShare(share.share)}
                </Text>
              </View>
              <View style={styles.track}>
                <View style={[styles.fill, { width: formatShare(share.share) }]} />
              </View>
              <Text style={[TYPE.captionSm, styles.shareMeta]}>
                {share.count} {share.count === 1 ? 'grain' : 'grains'}
              </Text>
            </View>
          ))}
        </View>
      ) : null}

      <Text style={[TYPE.captionSm, styles.definition]}>
        {showShares
          ? `${variety.grains} grains from ${variety.tiles} ${
              variety.tiles === 1 ? 'tile' : 'tiles'
            }. ${DEFINITION}`
          : DEFINITION}
      </Text>
      <Text style={[TYPE.captionSm, styles.experimentalNote]}>{EXPERIMENTAL_NOTE}</Text>
    </View>
  )
}

const styles = StyleSheet.create({
  section: {
    borderTopWidth: 1,
    borderTopColor: COLORS.hairline,
    backgroundColor: COLORS.canvas,
    paddingHorizontal: SPACING.lg,
    paddingVertical: SPACING.md,
    gap: SPACING.xs,
  },
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: SPACING.sm,
  },
  eyebrow: {
    color: COLORS.mute,
  },
  chip: {
    backgroundColor: COLORS.accentYellowPale,
    borderRadius: RADIUS.sm,
    paddingHorizontal: SPACING.sm,
    paddingVertical: SPACING.xxs,
  },
  chipText: {
    color: COLORS.ink,
  },
  headline: {
    color: COLORS.ink,
  },
  notice: {
    borderWidth: 1,
    borderColor: COLORS.error,
    backgroundColor: COLORS.surfaceSoft,
    borderRadius: RADIUS.sm,
    padding: SPACING.sm,
  },
  noticeText: {
    color: COLORS.body,
  },
  shares: {
    gap: SPACING.sm,
    marginTop: SPACING.xs,
  },
  shareRow: {
    gap: SPACING.xxs,
  },
  shareHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: SPACING.sm,
  },
  shareLabel: {
    color: COLORS.body,
    flex: 1,
  },
  shareValue: {
    color: COLORS.ink,
  },
  track: {
    height: BAR_HEIGHT,
    backgroundColor: COLORS.hairline,
  },
  fill: {
    height: BAR_HEIGHT,
    backgroundColor: COLORS.primary,
  },
  shareMeta: {
    color: COLORS.mute,
  },
  definition: {
    color: COLORS.mute,
    marginTop: SPACING.xs,
  },
  experimentalNote: {
    color: COLORS.mute,
  },
})

export default VarietySection

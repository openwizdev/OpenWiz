#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Pace {
    OnPace,
    Ahead,
    Behind,
}

pub fn classify_pace(
    (baseline_amount, baseline_time): (f64, i64),
    (current_amount, current_time): (f64, i64),
    (target_amount, target_time): (f64, i64),
    margin: f64,
) -> Pace {
    let expected = if current_time >= target_time {
        target_amount
    } else if current_time <= baseline_time {
        baseline_amount
    } else {
        let elapsed = i128::from(current_time) - i128::from(baseline_time);
        let duration = i128::from(target_time) - i128::from(baseline_time);
        let fraction = elapsed as f64 / duration as f64;
        baseline_amount + (target_amount - baseline_amount) * fraction
    };

    if current_amount > expected + margin {
        Pace::Ahead
    } else if current_amount < expected - margin {
        Pace::Behind
    } else {
        Pace::OnPace
    }
}

#[cfg(test)]
mod tests {
    use super::{Pace, classify_pace};

    #[test]
    fn follows_the_line_with_inclusive_margin_edges() {
        let baseline = (20.0, 100);
        let target = (60.0, 300);
        let margin = 5.0;

        for (current, expected) in [
            ((40.0, 200), Pace::OnPace),
            ((35.0, 200), Pace::OnPace),
            ((45.0, 200), Pace::OnPace),
            ((46.0, 200), Pace::Ahead),
            ((34.0, 200), Pace::Behind),
            ((55.0, 300), Pace::OnPace),
            ((65.0, 300), Pace::OnPace),
            ((66.0, 300), Pace::Ahead),
            ((54.0, 300), Pace::Behind),
        ] {
            assert_eq!(
                classify_pace(baseline, current, target, margin),
                expected,
                "pace at {current:?}"
            );
        }
    }
}

use super::*;
use chatgrid::{
    session::SessionState,
    world_audio::{AudioScene, AudioSettings},
};
use serde_json::json;
use std::sync::{Arc, RwLock};

#[tokio::test(flavor = "multi_thread", worker_threads = 2)]
#[ignore = "requires scripts/test_voice.py and a local LiveKit server"]
async fn real_room_positions_and_filters_remote_pcm() {
    let url = std::env::var("CHATGRID_TEST_VOICE_URL").unwrap();
    let sender_token = std::env::var("CHATGRID_TEST_VOICE_SENDER").unwrap();
    let receiver_token = std::env::var("CHATGRID_TEST_VOICE_RECEIVER").unwrap();
    let (input, device, frames) = crate::input_audio::InputAudio::simulated(48000);
    let (sender_mixer, _sender_output) =
        rodio::mixer::mixer(2.try_into().unwrap(), 48000.try_into().unwrap());
    let sender = Voice::connect(
        &url,
        &sender_token,
        sender_mixer,
        Arc::new(RwLock::new(AudioScene::default())),
        input.clone(),
    )
    .unwrap();
    let (tone_output, mut destination) = tokio::sync::watch::channel(frames);
    let tone = tokio::spawn(async move {
        let mut phase = 0usize;
        let mut tick = tokio::time::interval(Duration::from_millis(10));
        loop {
            tick.tick().await;
            let samples = (0..480)
                .map(|_| {
                    let sample =
                        (9000.0 * (phase as f64 * std::f64::consts::TAU / 100.0).sin()) as i16;
                    phase = (phase + 1) % 100;
                    sample
                })
                .collect();
            let _ = destination
                .borrow_and_update()
                .send(crate::input_audio::InputEvent::Samples(samples));
        }
    });
    let (mixer, mut pcm) = rodio::mixer::mixer(2.try_into().unwrap(), 48000.try_into().unwrap());
    let scene = Arc::new(RwLock::new(AudioScene::default()));
    let mut state = SessionState::default();
    state.apply(&json!({"type":"welcome","player":{"id":"listener","x":0,"y":0,"z":0,"facingDeg":0,"acousticZoneId":"floor:0"},
        "users":[{"id":"speaker","x":8,"y":0,"z":0,"acousticZoneId":"floor:0"}]})).unwrap();
    apply_scenario("right", &mut state, &scene);
    let voice = Voice::connect(
        &url,
        &receiver_token,
        mixer,
        scene.clone(),
        crate::input_audio::InputAudio::new(1.0),
    )
    .unwrap();
    tokio::join!(wait_until_joined(&sender), wait_until_joined(&voice));
    let calibration = crate::input_audio::Calibration::start(input.clone()).unwrap();
    let gain = tokio::time::timeout(Duration::from_secs(10), async {
        loop {
            let (left, right) = energy(&mut pcm);
            assert!(
                left + right < 0.01,
                "Local calibration must not transmit while muted"
            );
            if let Some(result) = calibration.result() {
                break result.unwrap();
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    })
    .await
    .unwrap();
    assert_eq!(gain, 1.25);
    input.set_gain(gain);
    sender.toggle_microphone();
    assert!(
        hear_side(&mut pcm, true).await,
        "Expected right-positioned voice; sender {:?}, listener {:?}",
        sender.messages().collect::<Vec<_>>(),
        voice.messages().collect::<Vec<_>>()
    );
    // Measure at the listener after transport and decoding, with distance fixed.
    let clear = settled_energy(&mut pcm).await;
    input.set_effect(chatgrid::effects::Effect {
        id: chatgrid::effects::EffectId::HighPass,
        level: 100.0,
    });
    let filtered = settled_energy(&mut pcm).await;
    assert!(
        clear > 0.2 && filtered < clear * 0.15,
        "480 Hz outbound tone: clear {clear}, high-pass {filtered}"
    );
    input.set_effect(Default::default());
    assert!(
        settled_energy(&mut pcm).await > clear * 0.4,
        "clearing the microphone effect should restore the received tone"
    );
    voice.messages().for_each(drop);
    scene
        .write()
        .unwrap()
        .set_voice_gains([("speaker".to_owned(), 0.0)].into());
    expect_silence(&mut pcm, "Personally muted voice").await;
    assert!(
        !voice
            .messages()
            .any(|message| message == "Test voice unsubscribed."),
        "Personal muting must keep the subscribed voice track ready"
    );
    scene.write().unwrap().set_voice_gains(Default::default());
    assert!(
        hear_side(&mut pcm, true).await,
        "Unmuting should restore the speaker"
    );
    voice.messages().for_each(drop);
    state.structures.insert("wall".into(), json!({"id":"wall","floorZ":0,"startX":4,"startY":0,"orientation":"vertical","length":1,"soundTransmission":0.0,"occlusionLowpassHz":800,"doors":[]}));
    scene
        .write()
        .unwrap()
        .update(&state, AudioSettings::default());
    expect_silence(&mut pcm, "Voice behind a solid wall").await;
    assert!(
        !voice
            .messages()
            .any(|message| message == "Test voice unsubscribed."),
        "Solid walls must attenuate voice without removing its subscription"
    );
    state.structures.clear();
    scene
        .write()
        .unwrap()
        .update(&state, AudioSettings::default());
    assert!(
        hear_side(&mut pcm, true).await,
        "Removing the wall should reveal the subscribed voice"
    );
    apply_scenario("above", &mut state, &scene);
    expect_silence(&mut pcm, "Out-of-range voice").await;
    apply_scenario("left", &mut state, &scene);
    assert!(
        hear_side(&mut pcm, false).await,
        "Returning voice should resubscribe on the left"
    );
    check_cabin_voice(&mut state, &scene, &mut pcm).await;
    let (replacement, replacement_output) = input.simulate_device(48000);
    tone_output.send_replace(replacement_output);
    device.disconnect_device();
    // Wait for the newly published track, so buffered audio from the old one
    // cannot satisfy the reception check.
    tokio::time::timeout(Duration::from_secs(10), async {
        let mut lost = false;
        loop {
            for message in sender.messages() {
                if message == "Microphone device interrupted." {
                    lost = true;
                }
                if lost && message == "Microphone unmuted." {
                    return;
                }
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    })
    .await
    .expect("the replacement microphone was not published");
    assert!(
        hear_side(&mut pcm, false).await,
        "Replacement microphone must reach the remote ear"
    );
    sender.mute();
    for _ in 0..80 {
        tokio::time::sleep(Duration::from_millis(10)).await;
        energy(&mut pcm);
    }
    let (left, right) = energy(&mut pcm);
    assert!(left + right < 0.01, "Muted microphone still audible");
    // Both real SFU participants are still connected for the grid's grant checks.
    let status = std::process::Command::new("uv")
        .current_dir(env!("CARGO_MANIFEST_DIR"))
        .args([
            "run",
            "--project",
            "../server",
            "--frozen",
            "python",
            "scripts/check_voice_grants.py",
        ])
        .status()
        .expect("start the grid's LiveKit grant smoke test");
    assert!(
        status.success(),
        "grid media grants were not enforced by the SFU"
    );
    replacement.disconnect_device();
    drop(voice);
    tone.abort();
    drop(sender);
}

async fn check_cabin_voice(
    state: &mut SessionState,
    scene: &Arc<RwLock<AudioScene>>,
    pcm: &mut impl Iterator<Item = f32>,
) {
    apply_scenario("closed", state, scene);
    expect_silence(pcm, "Outside speaker heard through a closed cabin").await;
    apply_scenario("cabin", state, scene);
    let centered = tokio::time::timeout(Duration::from_secs(10), async {
        loop {
            tokio::time::sleep(Duration::from_millis(10)).await;
            let (l, r) = energy(pcm);
            if l > 0.2 && r > 0.2 && (l - r).abs() < 0.05 * l {
                break;
            }
        }
    })
    .await;
    assert!(
        centered.is_ok(),
        "Two occupants must hear centered voice in a moving car"
    );

    apply_scenario("opening", state, scene);
    assert!(
        hear_side(pcm, false).await,
        "Opening the cabin should reveal the speaker outside"
    );
    apply_scenario("different_floor", state, scene);
    expect_silence(pcm, "Voice forty squares above the landing").await;
    apply_scenario("landed", state, scene);
    assert!(
        hear_side(pcm, false).await,
        "Voice should return after both users land"
    );
}

fn apply_scenario(name: &str, state: &mut SessionState, scene: &Arc<RwLock<AudioScene>>) {
    let path =
        std::env::var("CHATGRID_TEST_VOICE_SCENARIOS").expect("grid-generated voice scenarios");
    let scenarios: serde_json::Value =
        serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
    for packet in scenarios[name]
        .as_array()
        .expect("known grid voice scenario")
    {
        state.apply(packet).unwrap();
    }
    scene
        .write()
        .unwrap()
        .update(state, AudioSettings::default());
}

async fn wait_until_joined(voice: &Voice) {
    tokio::time::timeout(Duration::from_secs(65), async {
        loop {
            if let Some(message) = voice.messages().next() {
                assert_eq!(
                    message, "Test room joined.",
                    "Unexpected RTC connection result"
                );
                return;
            }
            assert!(
                !voice.disconnected(),
                "RTC room ended before the test joined"
            );
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await
    .expect("RTC connection did not complete");
}

async fn hear_side(pcm: &mut impl Iterator<Item = f32>, right: bool) -> bool {
    for _ in 0..1000 {
        tokio::time::sleep(Duration::from_millis(10)).await;
        let (l, r) = energy(pcm);
        let (near, far) = if right { (r, l) } else { (l, r) };
        if near > 0.2 && near > 1.5 * far {
            return true;
        }
    }
    false
}

async fn settled_energy(pcm: &mut impl Iterator<Item = f32>) -> f32 {
    let mut total = 0.0;
    let mut tick = tokio::time::interval(Duration::from_millis(10));
    for frame in 0..100 {
        tick.tick().await;
        let (left, right) = energy(pcm);
        if frame >= 70 {
            total += left + right;
        }
    }
    total / 30.0
}

async fn expect_silence(pcm: &mut impl Iterator<Item = f32>, context: &str) {
    for _ in 0..60 {
        tokio::time::sleep(Duration::from_millis(10)).await;
        energy(pcm);
    }
    let (l, r) = energy(pcm);
    assert!(l + r < 0.01, "{context} still audible: {l} {r}");
}

fn energy(pcm: &mut impl Iterator<Item = f32>) -> (f32, f32) {
    let mut energy = (0.0, 0.0);
    for _ in 0..480 {
        energy.0 += pcm.next().unwrap_or_default().abs();
        energy.1 += pcm.next().unwrap_or_default().abs();
    }
    energy
}
#[test]
fn revoking_voice_send_closes_the_existing_capture_gate() {
    let (tx, rx) = tokio::sync::watch::channel(false);
    let (_events, incoming) = std::sync::mpsc::channel();
    let voice = super::Voice {
        microphone: std::sync::Arc::new(tx),
        events: incoming,
    };
    let mut state = chatgrid::session::SessionState::default();
    state
        .apply(&serde_json::json!({"type":"auth_result","ok":true,"permissions":["voice.send"]}))
        .unwrap();
    assert!(state.permitted("voice.send"));
    voice.toggle_microphone();
    assert!(*rx.borrow());
    state
        .apply(&serde_json::json!({"type":"auth_permissions","permissions":["item.use"]}))
        .unwrap();
    assert!(!state.permitted("voice.send"));
    voice.mute();
    assert!(!*rx.borrow());
}

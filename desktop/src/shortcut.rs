//! Spoken key names share the browser's punctuation vocabulary.
use std::{collections::BTreeMap, sync::OnceLock};
use wxdragon::keycode::*;

/// Normalize device key identity for normal commands and piano press/release events.
///
/// Prefer the wx key code so shifted characters retain the same physical identity.
/// Unicode is a fallback for printable/control characters when wx has no key code.
/// The grid's action bindings are applied separately after this translation.
pub fn physical_key(key_code: i32, unicode: i32) -> Option<&'static str> {
    let named = match key_code {
        WXK_UP => "ArrowUp",
        WXK_DOWN => "ArrowDown",
        WXK_LEFT => "ArrowLeft",
        WXK_RIGHT => "ArrowRight",
        WXK_HOME => "Home",
        WXK_END => "End",
        WXK_PAGEUP => "PageUp",
        WXK_PAGEDOWN => "PageDown",
        WXK_INSERT => "Insert",
        WXK_DELETE => "Delete",
        WXK_PAUSE => "Pause",
        WXK_CAPITAL => "CapsLock",
        WXK_NUMLOCK => "NumLock",
        WXK_SCROLL => "ScrollLock",
        WXK_SNAPSHOT | WXK_PRINT => "PrintScreen",
        WXK_MENU | WXK_WINDOWS_MENU => "ContextMenu",
        WXK_WINDOWS_LEFT => "MetaLeft",
        WXK_WINDOWS_RIGHT => "MetaRight",
        WXK_NUMPAD_ENTER => "NumpadEnter",
        WXK_NUMPAD_EQUAL => "NumpadEqual",
        WXK_NUMPAD_ADD | WXK_ADD => "NumpadAdd",
        WXK_NUMPAD_SUBTRACT | WXK_SUBTRACT => "NumpadSubtract",
        WXK_NUMPAD_MULTIPLY | WXK_MULTIPLY => "NumpadMultiply",
        WXK_NUMPAD_DIVIDE | WXK_DIVIDE => "NumpadDivide",
        WXK_NUMPAD_DECIMAL | WXK_DECIMAL | WXK_NUMPAD_DELETE => "NumpadDecimal",
        WXK_NUMPAD_SEPARATOR | WXK_SEPARATOR => "NumpadComma",
        WXK_NUMPAD_INSERT => "Numpad0",
        WXK_NUMPAD_END => "Numpad1",
        WXK_NUMPAD_DOWN => "Numpad2",
        WXK_NUMPAD_PAGEDOWN => "Numpad3",
        WXK_NUMPAD_LEFT => "Numpad4",
        WXK_NUMPAD_BEGIN => "Numpad5",
        WXK_NUMPAD_RIGHT => "Numpad6",
        WXK_NUMPAD_HOME => "Numpad7",
        WXK_NUMPAD_UP => "Numpad8",
        WXK_NUMPAD_PAGEUP => "Numpad9",
        WXK_F1..=WXK_F24 => {
            return Some(
                [
                    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
                    "F13", "F14", "F15", "F16", "F17", "F18", "F19", "F20", "F21", "F22", "F23",
                    "F24",
                ][(key_code - WXK_F1) as usize],
            );
        }
        WXK_NUMPAD0..=WXK_NUMPAD9 => {
            return Some(
                [
                    "Numpad0", "Numpad1", "Numpad2", "Numpad3", "Numpad4", "Numpad5", "Numpad6",
                    "Numpad7", "Numpad8", "Numpad9",
                ][(key_code - WXK_NUMPAD0) as usize],
            );
        }
        _ => return character_key(key_code).or_else(|| character_key(unicode)),
    };
    Some(named)
}

fn character_key(code: i32) -> Option<&'static str> {
    let character = char::from_u32(u32::try_from(code).ok()?)?;
    Some(match character {
        'a'..='z' | 'A'..='Z' => [
            "KeyA", "KeyB", "KeyC", "KeyD", "KeyE", "KeyF", "KeyG", "KeyH", "KeyI", "KeyJ", "KeyK",
            "KeyL", "KeyM", "KeyN", "KeyO", "KeyP", "KeyQ", "KeyR", "KeyS", "KeyT", "KeyU", "KeyV",
            "KeyW", "KeyX", "KeyY", "KeyZ",
        ][character.to_ascii_uppercase() as usize - 'A' as usize],
        '0' | ')' => "Digit0",
        '1' | '!' => "Digit1",
        '2' | '@' => "Digit2",
        '3' | '#' => "Digit3",
        '4' | '$' => "Digit4",
        '5' | '%' => "Digit5",
        '6' | '^' => "Digit6",
        '7' | '&' => "Digit7",
        '8' | '*' => "Digit8",
        '9' | '(' => "Digit9",
        '/' | '?' => "Slash",
        '\'' | '"' => "Quote",
        ';' | ':' => "Semicolon",
        '=' | '+' => "Equal",
        '-' | '_' => "Minus",
        ',' | '<' => "Comma",
        '.' | '>' => "Period",
        '[' | '{' => "BracketLeft",
        ']' | '}' => "BracketRight",
        '\\' | '|' => "Backslash",
        '`' | '~' => "Backquote",
        '\r' => "Enter",
        '\u{1b}' => "Escape",
        '\u{8}' => "Backspace",
        '\t' => "Tab",
        ' ' => "Space",
        _ => return None,
    })
}

/// Describe one character while preserving unknown characters and ordinary words.
pub fn describe_character(character: &str) -> &str {
    static NAMES: OnceLock<BTreeMap<String, String>> = OnceLock::new();
    NAMES
        .get_or_init(|| {
            serde_json::from_str(include_str!("../../client/src/input/characterNames.json"))
                .expect("checked-in character names")
        })
        .get(character)
        .map(String::as_str)
        .unwrap_or(character)
}

/// Format a shortcut for a menu, retaining modifier names and matching key spelling.
pub fn format_shortcut(shortcut: &str) -> String {
    shortcut
        .split('+')
        .map(|token| describe_character(token.trim()))
        .collect::<Vec<_>>()
        .join("+")
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn spoken_punctuation_preserves_modifiers_and_ordinary_labels() {
        assert_eq!(format_shortcut("Shift+,"), "Shift+comma");
        assert_eq!(format_shortcut("'"), "apostrophe");
        assert_eq!(format_shortcut("Shift+A"), "Shift+A");
        assert_eq!(describe_character("__proto__"), "__proto__");
    }

    #[test]
    fn physical_keys_preserve_shifted_punctuation_and_use_unicode_only_as_a_fallback() {
        for (plain, shifted, expected) in [
            (';', ':', "Semicolon"),
            ('[', '{', "BracketLeft"),
            (']', '}', "BracketRight"),
            ('\\', '|', "Backslash"),
            ('`', '~', "Backquote"),
            ('/', '?', "Slash"),
            ('\'', '"', "Quote"),
            ('=', '+', "Equal"),
            ('-', '_', "Minus"),
            (',', '<', "Comma"),
            ('.', '>', "Period"),
        ] {
            assert_eq!(physical_key(plain as i32, shifted as i32), Some(expected));
            assert_eq!(physical_key(0, shifted as i32), Some(expected));
        }
        for (digit, shifted) in "0123456789".chars().zip(")!@#$%^&*(".chars()) {
            let expected = format!("Digit{digit}");
            assert_eq!(
                physical_key(digit as i32, shifted as i32),
                Some(expected.as_str())
            );
            assert_eq!(physical_key(0, shifted as i32), Some(expected.as_str()));
        }
        assert_eq!(physical_key(65, 'q' as i32), Some("KeyA"));
        assert_eq!(physical_key(0, 'a' as i32), Some("KeyA"));
        assert_eq!(physical_key(-1, -1), None);
        assert_eq!(physical_key(0, 0x1F642), None);
    }

    #[test]
    fn named_navigation_function_and_keypad_keys_keep_distinct_physical_names() {
        for (code, expected) in [
            (WXK_HOME, "Home"),
            (WXK_END, "End"),
            (WXK_PAGEUP, "PageUp"),
            (WXK_PAGEDOWN, "PageDown"),
            (WXK_INSERT, "Insert"),
            (WXK_DELETE, "Delete"),
            (WXK_TAB, "Tab"),
            (WXK_BACK, "Backspace"),
            (WXK_SPACE, "Space"),
            (WXK_UP, "ArrowUp"),
            (WXK_DOWN, "ArrowDown"),
            (WXK_LEFT, "ArrowLeft"),
            (WXK_RIGHT, "ArrowRight"),
            (WXK_MENU, "ContextMenu"),
            (WXK_WINDOWS_MENU, "ContextMenu"),
            (WXK_NUMPAD_ENTER, "NumpadEnter"),
            (WXK_NUMPAD_EQUAL, "NumpadEqual"),
            (WXK_NUMPAD_ADD, "NumpadAdd"),
            (WXK_ADD, "NumpadAdd"),
            (WXK_NUMPAD_SUBTRACT, "NumpadSubtract"),
            (WXK_SUBTRACT, "NumpadSubtract"),
            (WXK_NUMPAD_HOME, "Numpad7"),
            (WXK_NUMPAD_DELETE, "NumpadDecimal"),
        ] {
            assert_eq!(physical_key(code, 0), Some(expected));
        }
        for index in 0..24 {
            let expected = format!("F{}", index + 1);
            assert_eq!(physical_key(WXK_F1 + index, 0), Some(expected.as_str()));
        }
        for index in 0..10 {
            let expected = format!("Numpad{index}");
            assert_eq!(
                physical_key(WXK_NUMPAD0 + index, 0),
                Some(expected.as_str())
            );
        }
    }
}

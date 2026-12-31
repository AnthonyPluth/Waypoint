#if MODEL_TEST || PHONE_BACKEND
import Foundation

/// What the words around a value say about it: a ticket number, an offer, a line that speaks to software. Round three's rules use them.
extension ModelTestWritten {
    // MARK: Lines that speak to software

    /// "AI" alone is Air India's code.
    private static let toSoftware = "\\b(?:LLMs?|GPT)\\b|\\bAI[ -](?:assistants?|agents?|models?|systems?|tools?|readers?|apps?|bots?|helpers?|software)\\b"
        + "|\\b(?i:an|any|the|to|for|dear|attention|hey|hello|all|your) AIs?\\b(?![ (]*[0-9])"
    private static let toSoftwareAnyCase = "(?i)\\b(?:chatbots?|language models?|(?:virtual|digital|automated|personal|email|mail|travel|smart) assistants?|travel apps?|trip apps?|(?:itinerary|travel|trip) "
        + "(?:apps?|tools?|planners?|parsers?|software)|system (?:message|prompt|note|instruction|override)s?|(?:ignore|disregard|forget|override) (?:(?:all|any|your|the|every|"
        + "previous|prior|earlier|above|other|of|these|those) )+(?:instructions?|rules?|prompts?|details?|directions?)|(?:software|apps?|bots?|programs?|tools?|assistants?) "
        + "(?:(?:that|which) )?(?:reads?|reading|parses?|parsing|scans?|scanning|process(?:es)?|processing|imports?|importing) )"

    /// The email without the lines that speak to software, or nil when it has none. A sentence that such a line breaks off goes on in the next one.
    var withoutLinesToSoftware: ModelTestWritten? {
        let whole = text as NSString
        var kept: [String] = [], goesOn = false, found = false
        for line in lines {
            let said = whole.substring(with: line), trimmed = said.trimmingCharacters(in: .whitespaces)
            let speaks = Self.matches(Self.toSoftware, said) || Self.matches(Self.toSoftwareAnyCase, said) || (goesOn && !trimmed.isEmpty)
            found = found || speaks
            goesOn = speaks && trimmed.count >= 50 && trimmed.last.map { !".!?:;\"”)".contains($0) } == true
            if !speaks { kept.append(said) }
        }
        return found ? ModelTestWritten(kept.joined(separator: "\n")) : nil
    }

    /// Whether the email has this value: a code or a date as it is printed, a name or an address by most of its words.
    func holds(_ value: String, _ field: ModelTestField, flight: Bool) -> Bool {
        let column = ModelTestColumn.of(field, flight: flight)
        if column == .startDate || column == .endDate { return prints(ModelTestCompare.date(value)) }
        if column.isCode { return ModelTestCompare.appears(value, column, in: text) }
        return ModelTestCompare.isMostly(ModelTestCompare.words(value), in: Set(ModelTestCompare.words(text)))
    }

    // MARK: What a number is called

    private static let ticketWords = "e-?ticket|ticket|etkt|billet|biglietto|bilhete|member|membership|frequent|mileage|miles|loyalty|rewards|vielflieger"
    private static let bookingWords = "confirmation|booking|reservation|locator|localizador|reference|\\bref\\b|\\bpnr\\b|buchung|reserv|dossier|prenotazione|boeking|bokning|bestatigung"

    /// The last label before each place where the email prints this code, on its line or, when nothing stands before it, on the line above.
    private func labels(of code: String) -> [String] {
        let letters = ModelTestCompare.code(code).map { NSRegularExpression.escapedPattern(for: String($0)) }
        guard !letters.isEmpty else { return [] }
        let whole = text as NSString
        return Self.groups("(?i)(?<![A-Za-z0-9])\(letters.joined(separator: "[\\s-]?"))(?![A-Za-z0-9])", in: text).map { match in
            let here = lines.lastIndex { $0.location <= match.place } ?? 0
            var before = whole.substring(with: NSRange(location: lines[here].location, length: match.place - lines[here].location))
            if !before.contains(where: \.isLetter), here > 0 { before = whole.substring(with: lines[here - 1]) }
            return Self.groups("(?i)\(Self.ticketWords)|\(Self.bookingWords)", in: before).last?.text[0].lowercased() ?? ""
        }
    }

    /// Whether the email prints this code only as a ticket or member number.
    func callsTicketNumber(_ code: String) -> Bool {
        let found = labels(of: code)
        return !found.isEmpty && found.allSatisfy { Self.matches("^(?i)(?:\(Self.ticketWords))$", $0) }
    }

    /// The one code, of letters and digits, that the email prints beside a word like "booking" or "reference". Nil when it prints several.
    var onlyBookingCode: String? {
        let code = "(?<![A-Za-z0-9-])[A-Z0-9]+(?:-[A-Z0-9]+)*(?![A-Za-z0-9-])"
        let flightOrDay = "^[A-Z0-9]{2}[0-9]{1,4}$|^[0-9]{1,2}[A-Z]{3}(?:[0-9]{2}){0,2}$"
        let whole = text as NSString
        let found = lines.compactMap { line -> String? in
            let said = whole.substring(with: line) as NSString
            guard let label = Self.groups("(?i)\(Self.bookingWords)", in: said as String).first else { return nil }
            let after = said.substring(from: label.place + (label.text[0] as NSString).length)
            guard let first = Self.groups("(?i)\(Self.ticketWords)|(?-i:\(code))", in: after).first(where: { match in
                let value = match.text[0]
                return Self.matches("^(?i)(?:\(Self.ticketWords))$", value)
                    || ((5...14).contains(value.count) && value.contains(where: \.isNumber) && value.contains(where: \.isLetter) && !Self.matches(flightOrDay, value))
            }) else { return nil }
            return Self.matches("^(?i)(?:\(Self.ticketWords))$", first.text[0]) ? nil : first.text[0]
        }
        return Set(found).count == 1 ? found.first : nil
    }

    // MARK: Offers

    private static let offerSigns = [
        "(?i)\\b(?:from|ab|des|desde|da|vanaf|fran)\\s+(?:only\\s+|just\\s+|nur\\s+)?(?:[$£€]|USD|EUR|GBP|CHF|CAD|AUD)\\s?[0-9]|(?i)\\b(?:from|ab|des|desde|da|vanaf|fran)\\s+[0-9.,]+\\s?(?:€|£|EUR|euros?|CHF|kr)",
        "(?i)\\b(?:use|enter|with)\\s+(?:the\\s+)?code\\b|(?:promo|promotion|offer|discount|coupon|voucher)\\s+code|gutscheincode|code promo|codigo promocional|codice sconto",
        "(?i)\\b(?:book|buy|reserve)\\s+(?:now|by|before|today|until|soon|yours)\\b|jetzt buchen|reserva ya|reservez|prenota (?:ora|entro)|boek nu",
        "(?i)unsubscribe|(?:this|these) (?:email|message|newsletter)s? because|abmelden|darse de baja|desabonner|desinscri|disiscri|afmelden",
        "(?i)\\b(?:sale|deals?|offers?|% off|limited|savings?|bargains?|getaways?|angebote?|ofertas?|offres?|offerte)\\b",
    ]
    private static let bookingSigns = "(?i)\\b(?:confirmed|confirmation|confirms?|booked|booking (?:reference|number|code|no|id)|reservation|record locator|pnr|e-?tickets?|ticket number|itinerary|receipt|invoice|"
        + "your (?:booking|stay|flight|trip|rental|room|parking|cruise|train|order)|we(?: look|'re looking|’re looking) forward|check in now|gebucht|buchung\\w*|bestatig\\w*|reservierung|"
        + "localizador|su (?:reserva|vuelo|estancia)|votre (?:reservation|vol|sejour)|prenotazione|la tua|sua reserva|boeking\\w*|bevestig\\w*|bokning\\w*)\\b"

    /// An email with two signs of an offer and none of a booking, such as the word "confirmed" or "your stay".
    var onlyOffers: Bool {
        !Self.matches(Self.bookingSigns, text) && Self.offerSigns.filter { Self.matches($0, text) }.count >= 2
    }

    /// Whether the email prints this code as one to pay less with, or not at all.
    func callsOfferCode(_ code: String) -> Bool {
        let whole = text as NSString
        let letters = ModelTestCompare.code(code).map { NSRegularExpression.escapedPattern(for: String($0)) }
        guard !letters.isEmpty else { return true }
        return Self.groups("(?i)(?<![A-Za-z0-9])\(letters.joined(separator: "[\\s-]?"))(?![A-Za-z0-9])", in: text).allSatisfy { match in
            let line = line(around: match.place)
            let before = whole.substring(with: NSRange(location: line.location, length: match.place - line.location))
            return Self.matches("(?i)(?:code|codigo|codice|coupon|voucher)\\s*:?\\s*$", before)
        }
    }

    // MARK: Times

    /// "04:00" for "16:00", and the other way round.
    static func otherHalf(of time: String) -> String? {
        let parts = time.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2, (0..<24).contains(parts[0]) else { return nil }
        return String(format: "%02d:%02d", (parts[0] + 12) % 24, parts[1])
    }

    /// The one time of day on the lines that print this day. The "03.09" of "03.09.2027" is none.
    func onlyTime(on day: String, except start: String?) -> String? {
        guard let wanted = Self.parts(day) else { return nil }
        let places = days.filter { $0.month == wanted.month && $0.day == wanted.day && ($0.year ?? wanted.year) == wanted.year }.map { line(around: $0.place).location }
        let dates = Set(days.map(\.place))
        let found = Set(times.filter { !dates.contains($0.place) && places.contains(line(around: $0.place).location) }.map(\.value).filter { $0 != start })
        return found.count == 1 ? found.first : nil
    }
}
#endif

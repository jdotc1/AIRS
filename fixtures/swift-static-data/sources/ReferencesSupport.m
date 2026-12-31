// What Swift does not write: sends to super through __objc_superrefs, and loads through __objc_classrefs and
// __objc_protorefs by Clang. Owned, invented names; compiled and inspected, never run.
#import <Foundation/Foundation.h>

@protocol WovenBasketCarrying <NSObject>
- (void)carryTheBasket;
@end

@interface WovenBasket : NSObject
+ (instancetype)freshBasket;
- (void)fillWithAcorns;
@end

@implementation WovenBasket
+ (instancetype)freshBasket { return [[WovenBasket alloc] init]; }
+ (NSString *)description { return [super description]; }
- (NSString *)description { return [super description]; }
- (instancetype)init { return [super init]; }
- (void)fillWithAcorns {}
@end

Protocol *WovenBasketProtocol(void) { return @protocol(WovenBasketCarrying); }
BOOL WovenBasketCheck(id thing) { return [thing conformsToProtocol:@protocol(WovenBasketCarrying)] && [thing isKindOfClass:[NSMutableString class]]; }
void WovenBasketUse(void) { [[WovenBasket freshBasket] fillWithAcorns]; }
SEL WovenBasketSelector(void) { return @selector(fillWithAcorns); }
